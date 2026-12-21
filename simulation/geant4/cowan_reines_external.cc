// Particles from outside the detector, for the background control studies.
// E11: a 2 MeV neutron beam on the side of the E10 detector, behind an optional shield.
// E12: 4 GeV cosmic-ray muons through the top of the five-layer, two-triad stack.
#include "DetectorConstruction.hh"

#include "CLHEP/Random/MTwistEngine.h"
#include "FTFP_BERT_HP.hh"
#include "G4Event.hh"
#include "G4HadronicProcess.hh"
#include "G4HadronicProcessType.hh"
#include "G4MuonMinus.hh"
#include "G4MuonPlus.hh"
#include "G4Navigator.hh"
#include "G4Neutron.hh"
#include "G4ParticleGun.hh"
#include "G4PhysicalConstants.hh"
#include "G4ProcessManager.hh"
#include "G4RunManager.hh"
#include "G4Step.hh"
#include "G4TransportationManager.hh"
#include "G4UserEventAction.hh"
#include "G4UserSteppingAction.hh"
#include "G4VUserPrimaryGeneratorAction.hh"
#include "G4Version.hh"
#include "Randomize.hh"

#include <algorithm>
#include <array>
#include <charconv>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace {
constexpr double kProductionCut = 0.1 * mm;
// The E05 response bin. Bins are numbered inside Geant4 so that host code never rounds a time.
constexpr double kBinWidth = 125 * ns;
constexpr double kNeutronEnergy = 2 * MeV;
constexpr double kNeutronSourceY = -1600 * mm;
constexpr double kMuonEnergy = 4 * GeV;
constexpr double kMuonStartGap = 4 * mm;

enum class Study { E11, E12 };

struct Layer {
  const char* name;
  bool scintillator;
};
// Volumes whose first entry by the primary is recorded, in placement order along x.
constexpr std::array<Layer, 4> kE11Layers{{{"Shield", false}, {"T0:L", true}, {"Target", false},
                                           {"T0:R", true}}};
constexpr std::array<Layer, 5> kE12Layers{{{"S1", true}, {"A", false}, {"S2", true}, {"B", false},
                                           {"S3", true}}};

int PositiveInteger(std::string_view value) {
  int number = 0;
  auto result = std::from_chars(value.data(), value.data() + value.size(), number);
  if (result.ec != std::errc{} || result.ptr != value.data() + value.size() || number <= 0) {
    throw std::runtime_error("Expected a positive 32-bit integer");
  }
  return number;
}

double Decimal(std::string_view value) {
  double number = 0;
  auto result = std::from_chars(value.data(), value.data() + value.size(), number);
  if (result.ec != std::errc{} || result.ptr != value.data() + value.size() || !std::isfinite(number)) {
    throw std::runtime_error("Expected a finite decimal number");
  }
  return number;
}

struct Settings {
  Study study;
  int seed = 0, count = 0;
  double shieldThickness = 0, saltMassFraction = 0;
  std::filesystem::path output;
};

class Source final : public G4VUserPrimaryGeneratorAction {
public:
  explicit Source(Study study) : fStudy(study) {}

  void GeneratePrimaries(G4Event* event) override {
    auto sample = [](double half) { return half * (2 * G4UniformRand() - 1); };
    if (fStudy == Study::E11) {
      // A parallel beam spread over the side face of the stack (x: tanks and target, z: face).
      const double x = sample(DetectorConstruction::SingleTriadHalfX);
      const double z = sample(DetectorConstruction::FaceHalf);
      fGun.SetParticleDefinition(G4Neutron::Definition());
      fGun.SetParticleEnergy(kNeutronEnergy);
      fGun.SetParticlePosition({x, kNeutronSourceY, z});
      fGun.SetParticleMomentumDirection({0, 1, 0});
    } else {
      // A cos^2 zenith intensity crosses a horizontal face as cos^3 per solid angle, so the
      // cosine is the fourth root of a uniform number. The stack's top is its -x face.
      const double y = sample(DetectorConstruction::FaceHalf);
      const double z = sample(DetectorConstruction::FaceHalf);
      const double cosTheta = std::pow(G4UniformRand(), 0.25);
      const double phi = twopi * G4UniformRand();
      const double sinTheta = std::sqrt((1 - cosTheta) * (1 + cosTheta));
      const G4ThreeVector direction{cosTheta, sinTheta * std::cos(phi), sinTheta * std::sin(phi)};
      const G4ThreeVector entry{-DetectorConstruction::TwoTriadHalfX, y, z};
      G4ParticleDefinition* muon = G4MuonMinus::Definition();
      if (event->GetEventID() % 2) muon = G4MuonPlus::Definition();
      fGun.SetParticleDefinition(muon);
      fGun.SetParticleEnergy(kMuonEnergy);
      fGun.SetParticlePosition(entry - direction * (kMuonStartGap / cosTheta));
      fGun.SetParticleMomentumDirection(direction);
    }
    fGun.GeneratePrimaryVertex(event);
  }

private:
  Study fStudy;
  G4ParticleGun fGun{1};
};

struct Bin {
  double energy = 0, firstTime = 0;
  long long steps = 0;
};

struct Entry {
  double time = 0, energy = 0;
};

struct EventRecord {
  int id = -1;
  const char* outcome = nullptr;
  G4String volume, process;
  double time = 0, energy = 0;
  int captureZ = 0, captureA = 0;
  std::map<std::pair<int, long long>, Bin> bins;  // (scintillator index, time bin)
  std::map<int, Entry> entries;                   // layer index -> first entry of the primary
};

class Output {
public:
  explicit Output(const std::filesystem::path& directory) {
    if (!std::filesystem::create_directory(directory)) {
      throw std::runtime_error("Output directory already exists");
    }
    Open(fPrimaries, directory / "primaries.csv",
         "event_id,pdg,x_mm,y_mm,z_mm,ux,uy,uz,kinetic_mev");
    Open(fFates, directory / "fates.csv",
         "event_id,outcome,volume,process,time_us,pre_end_kinetic_mev,capture_z,capture_a");
    Open(fEntries, directory / "entries.csv", "event_id,volume,time_us,kinetic_mev");
    Open(fCaptures, directory / "captures.csv",
         "event_id,track_id,parent_id,volume,time_us,pre_capture_kinetic_mev,capture_z,capture_a");
    Open(fDeposits, directory / "deposits.csv",
         "event_id,detector_id,bin,first_time_us,energy_mev,steps");
  }

  void Finish(int requested) {
    if (fCompleted != requested) throw std::runtime_error("Transport completed an unexpected event count");
    for (auto stream : {&fPrimaries, &fFates, &fEntries, &fCaptures, &fDeposits}) stream->close();
  }

  std::ofstream fPrimaries, fFates, fEntries, fCaptures, fDeposits;
  int fCompleted = 0;

private:
  static void Open(std::ofstream& stream, const std::filesystem::path& path, const char* header) {
    stream.exceptions(std::ios::failbit | std::ios::badbit);
    stream.open(path);
    stream << std::setprecision(17) << header << '\n';
  }
};

bool IsCapture(const G4VProcess* process) {
  return process && process->GetProcessSubType() == fCapture;
}

std::pair<int, int> CaptureNucleus(const G4VProcess* process) {
  const auto hadronic = dynamic_cast<const G4HadronicProcess*>(process);
  if (!hadronic) throw std::runtime_error("Unexpected neutron capture process");
  const auto nucleus = hadronic->GetTargetNucleus();
  const int z = nucleus->GetZ_asInt(), a = nucleus->GetA_asInt();
  if (z < 1 || a < z) throw std::runtime_error("Invalid capture nucleus");
  return {z, a};
}

class EventAction final : public G4UserEventAction {
public:
  EventAction(EventRecord& record, Output& output, std::vector<Layer> layers)
      : fRecord(record), fOutput(output), fLayers(std::move(layers)) {}

  void BeginOfEventAction(const G4Event* event) override {
    fRecord = EventRecord{};
    fRecord.id = event->GetEventID();
  }

  void EndOfEventAction(const G4Event* event) override {
    if (event->IsAborted() || !fRecord.outcome || fRecord.id != fOutput.fCompleted ||
        event->GetNumberOfPrimaryVertex() != 1 || event->GetPrimaryVertex()->GetNumberOfParticle() != 1) {
      throw std::runtime_error("Missing completed primary");
    }
    const auto vertex = event->GetPrimaryVertex();
    const auto primary = vertex->GetPrimary();
    const auto position = vertex->GetPosition() / mm;
    const auto direction = primary->GetMomentumDirection();
    fOutput.fPrimaries << fRecord.id << ',' << primary->GetPDGcode() << ',' << position.x() << ','
                       << position.y() << ',' << position.z() << ',' << direction.x() << ','
                       << direction.y() << ',' << direction.z() << ','
                       << primary->GetKineticEnergy() / MeV << '\n';
    auto& fate = fOutput.fFates;
    fate << fRecord.id << ',' << fRecord.outcome << ',' << fRecord.volume << ',' << fRecord.process
         << ',' << fRecord.time / microsecond << ',' << fRecord.energy / MeV << ',';
    if (fRecord.captureZ) fate << fRecord.captureZ;
    fate << ',';
    if (fRecord.captureA) fate << fRecord.captureA;
    fate << '\n';
    for (const auto& [layer, entry] : fRecord.entries) {
      fOutput.fEntries << fRecord.id << ',' << fLayers[layer].name << ',' << entry.time / microsecond
                       << ',' << entry.energy / MeV << '\n';
    }
    for (const auto& [key, bin] : fRecord.bins) {
      fOutput.fDeposits << fRecord.id << ',' << fLayers[key.first].name << ',' << key.second << ','
                        << bin.firstTime / microsecond << ',' << bin.energy / MeV << ','
                        << bin.steps << '\n';
    }
    ++fOutput.fCompleted;
  }

private:
  EventRecord& fRecord;
  Output& fOutput;
  std::vector<Layer> fLayers;
};

class SteppingAction final : public G4UserSteppingAction {
public:
  SteppingAction(EventRecord& record, Output& output, std::vector<Layer> layers)
      : fRecord(record), fOutput(output), fLayers(std::move(layers)) {}

  void UserSteppingAction(const G4Step* step) override {
    const auto track = step->GetTrack();
    const auto pre = step->GetPreStepPoint();
    const auto post = step->GetPostStepPoint();
    const auto& volume = pre->GetPhysicalVolume()->GetName();
    const double energy = step->GetTotalEnergyDeposit();
    if (energy > 0) {
      const int layer = Index(volume);
      if (layer >= 0 && fLayers[layer].scintillator) {
        const double time = post->GetGlobalTime();
        const auto bin = static_cast<long long>(std::floor(time / kBinWidth));
        auto [item, created] = fRecord.bins.try_emplace({layer, bin});
        auto& sum = item->second;
        sum.firstTime = created ? time : std::min(sum.firstTime, time);
        sum.energy += energy;
        ++sum.steps;
      }
    }
    const bool primary = track->GetParentID() == 0;
    if (primary && post->GetStepStatus() == fGeomBoundary && post->GetPhysicalVolume()) {
      const int next = Index(post->GetPhysicalVolume()->GetName());
      if (next >= 0) fRecord.entries.try_emplace(next, Entry{post->GetGlobalTime(), post->GetKineticEnergy()});
    }
    const auto status = track->GetTrackStatus();
    if (status != fStopAndKill && status != fKillTrackAndSecondaries) return;
    const auto process = post->GetProcessDefinedStep();
    const bool capture = track->GetDefinition() == G4Neutron::Definition() && IsCapture(process);
    std::pair<int, int> nucleus{0, 0};
    if (capture) {
      nucleus = CaptureNucleus(process);
      fOutput.fCaptures << fRecord.id << ',' << track->GetTrackID() << ',' << track->GetParentID() << ','
                        << volume << ',' << post->GetGlobalTime() / microsecond << ','
                        << pre->GetKineticEnergy() / MeV << ',' << nucleus.first << ','
                        << nucleus.second << '\n';
    }
    if (!primary) return;
    fRecord.volume = volume;
    fRecord.process = process ? process->GetProcessName() : "";
    fRecord.time = post->GetGlobalTime();
    fRecord.energy = pre->GetKineticEnergy();
    if (capture) {
      fRecord.captureZ = nucleus.first;
      fRecord.captureA = nucleus.second;
      fRecord.outcome = "captured";
    } else {
      fRecord.outcome = post->GetStepStatus() == fWorldBoundary ? "escaped" : "stopped";
    }
  }

private:
  int Index(const G4String& name) const {
    for (std::size_t i = 0; i < fLayers.size(); ++i) {
      if (name == fLayers[i].name) return static_cast<int>(i);
    }
    return -1;
  }

  EventRecord& fRecord;
  Output& fOutput;
  std::vector<Layer> fLayers;
};

void CheckGeometry(const Settings& settings) {
  // Probe each boundary a millimetre inside and outside along the stack and the shield axis.
  std::vector<std::pair<G4ThreeVector, const char*>> probes;
  if (settings.study == Study::E12) {
    for (auto [x, name] : std::vector<std::pair<double, const char*>>{
             {-947, "World"}, {-945, "S1"}, {-367, "S1"}, {-365, "A"}, {-291, "A"}, {-289, "S2"},
             {289, "S2"}, {291, "B"}, {365, "B"}, {367, "S3"}, {945, "S3"}, {947, "World"}}) {
      probes.push_back({{x * mm, 0, 0}, name});
    }
  } else {
    for (auto [x, name] : std::vector<std::pair<double, const char*>>{
             {-619, "World"}, {-617, "T0:L"}, {-39, "T0:L"}, {-37, "Target"}, {37, "Target"},
             {39, "T0:R"}, {617, "T0:R"}, {619, "World"}}) {
      probes.push_back({{x * mm, 0, 0}, name});
    }
    const double face = DetectorConstruction::FaceHalf, shield = settings.shieldThickness;
    probes.push_back({{0, -face + 1 * mm, 0}, "Target"});
    probes.push_back({{0, -face - 1 * mm, 0}, shield > 0 ? "Shield" : "World"});
    if (shield > 0) {
      probes.push_back({{0, -face - shield + 1 * mm, 0}, "Shield"});
      probes.push_back({{0, -face - shield - 1 * mm, 0}, "World"});
    }
    probes.push_back({{0, kNeutronSourceY, 0}, "World"});
  }
  auto navigator = G4TransportationManager::GetTransportationManager()->GetNavigatorForTracking();
  for (const auto& [point, name] : probes) {
    auto volume = navigator->LocateGlobalPointAndSetup(point, nullptr, false);
    if (!volume || volume->GetName() != name) throw std::runtime_error("Geometry probe failed");
  }
}

void WriteConditions(const Settings& settings) {
  const bool e11 = settings.study == Study::E11;
  const double salt = settings.saltMassFraction;
  std::ofstream out;
  out.exceptions(std::ios::failbit | std::ios::badbit);
  out.open(settings.output / "conditions.json");
  out << std::setprecision(17) << "{\n  \"study\": \"" << (e11 ? "e11" : "e12") << '"'
      << ",\n  \"seed\": " << settings.seed << ",\n  \"completed\": " << settings.count
      << ",\n  \"primary\": \"" << (e11 ? "neutron" : "mu- (even event), mu+ (odd event)") << '"'
      << ",\n  \"kinetic_energy_mev\": " << (e11 ? kNeutronEnergy : kMuonEnergy) / MeV
      << ",\n  \"source\": \""
      << (e11 ? "parallel +y beam, uniform over |x| < 618 mm and |z| < 500 mm at y = -1600 mm"
              : "cos^2 zenith intensity through the top face x = -946 mm, started 4 mm above")
      << '"' << ",\n  \"layout\": \"" << (e11 ? "single_triad" : "two_triads") << '"'
      << ",\n  \"shield_thickness_mm\": " << settings.shieldThickness / mm
      << ",\n  \"shield_material\": \"G4_WATER\",\n  \"shield_density_g_cm3\": "
      << DetectorConstruction::ShieldDensity
      << ",\n  \"world_half_mm\": " << DetectorConstruction::ExtendedWorldHalf / mm
      << ",\n  \"cdcl2_mass_fraction\": " << salt
      << ",\n  \"solution_density_g_cm3\": " << DetectorConstruction::SolutionDensity(salt) / (g / cm3)
      << ",\n  \"cd_per_h\": " << DetectorConstruction::CadmiumPerHydrogen(salt)
      << ",\n  \"target_composition\": \"isotope_components\""
      << ",\n  \"bin_width_us\": " << kBinWidth / microsecond
      << ",\n  \"production_cut_mm\": " << kProductionCut / mm
      << ",\n  \"geant4_version_code\": " << G4VERSION_NUMBER
      << ",\n  \"physics_list\": \"FTFP_BERT_HP\",\n  \"neutron_processes\": [";
  const auto manager = G4Neutron::Definition()->GetProcessManager();
  const auto processes = manager->GetProcessList();
  for (int i = 0; i < manager->GetProcessListLength(); ++i) {
    if (i) out << ", ";
    out << std::quoted((*processes)[i]->GetProcessName());
  }
  out << "]\n}\n";
  out.close();
}

Settings Parse(int argc, char** argv) {
  const std::string_view usage =
      "Usage: cowan_reines_external e11 SEED EVENTS NEW_OUTPUT_DIRECTORY SHIELD_MM CDCL2_MASS_FRACTION\n"
      "       cowan_reines_external e12 SEED EVENTS NEW_OUTPUT_DIRECTORY";
  if (argc < 2) throw std::invalid_argument(std::string(usage));
  const std::string_view study = argv[1];
  Settings settings;
  if (study == "e11" && argc == 7) {
    settings.study = Study::E11;
    settings.shieldThickness = Decimal(argv[5]) * mm;
    settings.saltMassFraction = Decimal(argv[6]);
  } else if (study == "e12" && argc == 5) {
    settings.study = Study::E12;
    // The five-layer stack uses the most concentrated E10 target, Cd/H = 0.010.
    settings.saltMassFraction = 0.1691;
  } else {
    throw std::invalid_argument(std::string(usage));
  }
  settings.seed = PositiveInteger(argv[2]);
  settings.count = PositiveInteger(argv[3]);
  settings.output = argv[4];
  return settings;
}
}

int main(int argc, char** argv) {
  try {
    const auto settings = Parse(argc, argv);
    const bool e11 = settings.study == Study::E11;
    DetectorConstruction::Options options{DetectorConstruction::TargetComposition::IsotopeComponents,
                                          settings.saltMassFraction,
                                          e11 ? DetectorConstruction::Layout::SingleTriad
                                              : DetectorConstruction::Layout::TwoTriads,
                                          settings.shieldThickness,
                                          DetectorConstruction::ExtendedWorldHalf};
    auto detector = new DetectorConstruction(options);
    std::vector<Layer> layers = e11 ? std::vector<Layer>(kE11Layers.begin(), kE11Layers.end())
                                    : std::vector<Layer>(kE12Layers.begin(), kE12Layers.end());
    Output output(settings.output);
    EventRecord record;
    CLHEP::MTwistEngine engine(settings.seed);
    G4Random::setTheEngine(&engine);
    G4RunManager manager;
    manager.SetUserInitialization(detector);
    auto physics = new FTFP_BERT_HP();
    physics->SetDefaultCutValue(kProductionCut);
    manager.SetUserInitialization(physics);
    manager.SetUserAction(new Source(settings.study));
    manager.SetUserAction(new EventAction(record, output, layers));
    manager.SetUserAction(new SteppingAction(record, output, layers));
    manager.Initialize();
    CheckGeometry(settings);
    manager.BeamOn(settings.count);
    output.Finish(settings.count);
    WriteConditions(settings);
    std::cout << "Completed " << settings.count << " events, seed " << settings.seed << '\n';
    return 0;
  } catch (const std::invalid_argument& error) {
    std::cerr << error.what() << '\n';
    return 2;
  } catch (const std::exception& error) {
    std::cerr << "External transport failed: " << error.what() << '\n';
    return 1;
  }
}
