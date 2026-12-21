// E07: one inverse beta decay per event. The positron and the neutron are read from a
// primaries CSV written in Python (scripts/make_e07_primaries.py) and start together from
// one vertex at time zero. Plan: docs/e07_ibd_cadmium_plan.md.
#include "DetectorConstruction.hh"

#include "CLHEP/Random/MTwistEngine.h"
#include "FTFP_BERT_HP.hh"
#include "G4DynamicParticle.hh"
#include "G4EmParameters.hh"
#include "G4EmProcessSubType.hh"
#include "G4Element.hh"
#include "G4Event.hh"
#include "G4Gamma.hh"
#include "G4HadronicProcess.hh"
#include "G4HadronicProcessType.hh"
#include "G4IonisParamMat.hh"
#include "G4Isotope.hh"
#include "G4Material.hh"
#include "G4NistManager.hh"
#include "G4Navigator.hh"
#include "G4Neutron.hh"
#include "G4PhysicalConstants.hh"
#include "G4Positron.hh"
#include "G4PrimaryParticle.hh"
#include "G4PrimaryVertex.hh"
#include "G4ProcessManager.hh"
#include "G4RunManager.hh"
#include "G4Step.hh"
#include "G4TransportationManager.hh"
#include "G4UserEventAction.hh"
#include "G4UserSteppingAction.hh"
#include "G4UserTrackingAction.hh"
#include "G4VUserPrimaryGeneratorAction.hh"
#include "G4Version.hh"
#include "G4eeToTwoGammaModel.hh"
#include "G4eplusAnnihilation.hh"
#include "Randomize.hh"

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
#include <unordered_map>
#include <vector>

namespace {
constexpr double kProductionCut = 0.1 * mm;
constexpr const char* kPrimaryHeader = "event_id,particle,kinetic_mev,x_mm,y_mm,z_mm,ux,uy,uz";
enum Origin { kPositron = 0, kNeutron = 1 };
constexpr std::array<const char*, 2> kOriginNames{"e+", "neutron"};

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

struct Primary {
  Origin origin;
  double kinetic;
  G4ThreeVector position, direction;
};

std::vector<std::string_view> Split(std::string_view line) {
  std::vector<std::string_view> fields;
  std::size_t start = 0;
  for (std::size_t comma; (comma = line.find(',', start)) != std::string_view::npos; start = comma + 1) {
    fields.push_back(line.substr(start, comma - start));
  }
  fields.push_back(line.substr(start));
  return fields;
}

// Each event has one or two rows: at most one positron, then at most one neutron, from one
// vertex inside the target. Events are numbered 0, 1, 2, ... without gaps.
std::vector<std::vector<Primary>> ReadPrimaries(const std::filesystem::path& path) {
  std::ifstream in(path);
  if (!in) throw std::runtime_error("Cannot open the primaries CSV");
  std::string line;
  if (!std::getline(in, line) || line != kPrimaryHeader) throw std::runtime_error("Unexpected primaries header");
  std::vector<std::vector<Primary>> events;
  while (std::getline(in, line)) {
    const auto fields = Split(line);
    if (fields.size() != 9) throw std::runtime_error("Primaries row must have nine fields");
    int id = -1;
    auto parsed = std::from_chars(fields[0].data(), fields[0].data() + fields[0].size(), id);
    if (parsed.ec != std::errc{} || parsed.ptr != fields[0].data() + fields[0].size()) {
      throw std::runtime_error("Invalid event_id in primaries");
    }
    Origin origin;
    if (fields[1] == "e+") origin = kPositron;
    else if (fields[1] == "neutron") origin = kNeutron;
    else throw std::runtime_error("Primaries particle must be e+ or neutron");
    std::array<double, 7> value{};
    for (int i = 0; i < 7; ++i) value[i] = Decimal(fields[i + 2]);
    const Primary primary{origin, value[0] * MeV, G4ThreeVector(value[1], value[2], value[3]) * mm,
                          G4ThreeVector(value[4], value[5], value[6])};
    if (!(primary.kinetic > 0) || std::abs(primary.direction.mag() - 1) > 1e-9) {
      throw std::runtime_error("Invalid primary energy or direction");
    }
    const auto& p = primary.position;
    if (std::abs(p.x()) > DetectorConstruction::TargetHalfX || std::abs(p.y()) > DetectorConstruction::FaceHalf ||
        std::abs(p.z()) > DetectorConstruction::FaceHalf) {
      throw std::runtime_error("Primary vertex outside the target");
    }
    if (id == static_cast<int>(events.size())) {
      events.emplace_back();
    } else if (id != static_cast<int>(events.size()) - 1) {
      throw std::runtime_error("Primaries events must be numbered from zero without gaps");
    }
    auto& event = events.back();
    if (!event.empty() && (event.size() == 2 || event.front().origin >= origin ||
                           event.front().position != primary.position)) {
      throw std::runtime_error("An event needs one vertex and at most one e+ followed by one neutron");
    }
    event.push_back(primary);
  }
  if (events.empty()) throw std::runtime_error("No primaries");
  return events;
}

class Source final : public G4VUserPrimaryGeneratorAction {
public:
  explicit Source(const std::vector<std::vector<Primary>>& events) : fEvents(events) {}

  void GeneratePrimaries(G4Event* event) override {
    const auto& primaries = fEvents.at(event->GetEventID());
    auto vertex = new G4PrimaryVertex(primaries.front().position, 0);
    for (const auto& primary : primaries) {
      auto particle = new G4PrimaryParticle(primary.origin == kPositron
                                                ? static_cast<G4ParticleDefinition*>(G4Positron::Definition())
                                                : G4Neutron::Definition());
      particle->SetKineticEnergy(primary.kinetic);
      particle->SetMomentumDirection(primary.direction);
      vertex->SetPrimary(particle);
    }
    event->AddPrimaryVertex(vertex);
  }

private:
  const std::vector<std::vector<Primary>>& fEvents;
};

struct Fate {
  int trackId = 0;
  const char* outcome = nullptr;
  G4String volume, process;
  double time = 0, energy = 0;
  int captureZ = 0, captureA = 0;
};

struct EventRecord {
  int id = -1;
  std::array<Fate, 2> fates;  // indexed by Origin
  std::unordered_map<int, Origin> origin;
  std::unordered_map<int, int> capturePhoton;  // track -> capture photon of the primary neutron
};

class Output {
public:
  explicit Output(const std::filesystem::path& directory) {
    if (!std::filesystem::create_directory(directory)) {
      throw std::runtime_error("Output directory already exists");
    }
    Open(fPrimaries, directory / "primaries.csv", kPrimaryHeader);
    Open(fFates, directory / "fates.csv",
         "event_id,particle,track_id,outcome,volume,process,time_us,pre_end_kinetic_mev,capture_z,capture_a");
    Open(fCaptures, directory / "captures.csv",
         "event_id,track_id,parent_id,volume,time_us,pre_capture_kinetic_mev,capture_z,capture_a");
    Open(fCapturePhotons, directory / "capture_photons.csv", "event_id,track_id,energy_mev");
    Open(fAnnihilations, directory / "annihilation_photons.csv",
         "event_id,positron_track_id,origin,mode,time_us,volume,energy_mev,ux,uy,uz");
    Open(fFlights, directory / "flight_checks.csv",
         "event_id,kinetic_mev,energy_residual_mev,momentum_residual_mev_c");
    Open(fDeposits, directory / "deposits.csv",
         "deposit_id,event_id,detector_id,time_us,energy_mev,origin,capture_photon_track_id");
  }

  void Finish(int requested) {
    if (fCompleted != requested) throw std::runtime_error("Transport completed an unexpected event count");
    for (auto stream : {&fPrimaries, &fFates, &fCaptures, &fCapturePhotons, &fAnnihilations, &fFlights,
                        &fDeposits}) {
      stream->close();
    }
  }

  std::ofstream fPrimaries, fFates, fCaptures, fCapturePhotons, fAnnihilations, fFlights, fDeposits;
  int fCompleted = 0;
  long long fNextDeposit = 0;

private:
  static void Open(std::ofstream& stream, const std::filesystem::path& path, const char* header) {
    stream.exceptions(std::ios::failbit | std::ios::badbit);
    stream.open(path);
    stream << std::setprecision(17) << header << '\n';
  }
};

// The E05 check of in-flight annihilation: read the incoming four-momentum after continuous
// slowing and scattering, and record the energy and momentum residuals of the two photons.
class CheckedTwoGamma final : public G4eeToTwoGammaModel {
public:
  CheckedTwoGamma(Output& output, const EventRecord& record) : fOutput(output), fRecord(record) {}
  void SampleSecondaries(std::vector<G4DynamicParticle*>* particles, const G4MaterialCutsCouple* couple,
                         const G4DynamicParticle* incoming, double minEnergy, double maxEnergy) override {
    const auto start = particles->size();
    G4eeToTwoGammaModel::SampleSecondaries(particles, couple, incoming, minEnergy, maxEnergy);
    if (particles->size() != start + 2) throw std::runtime_error("Expected two annihilation photons");
    const auto a = (*particles)[start], b = (*particles)[start + 1];
    const double residual = a->GetTotalEnergy() + b->GetTotalEnergy() - incoming->GetTotalEnergy() - electron_mass_c2;
    const auto momentum = a->GetMomentum() + b->GetMomentum() - incoming->GetMomentum();
    fOutput.fFlights << fRecord.id << ',' << incoming->GetKineticEnergy() / MeV << ',' << residual / MeV << ','
                     << momentum.mag() / MeV << '\n';
  }

private:
  Output& fOutput;
  const EventRecord& fRecord;
};

// FTFP_BERT_HP as in E06/E10, with the E05 positron settings. G4EmStandardPhysics resets the
// EM parameters when it is constructed, so they are set after the base constructor.
class IbdPhysics final : public FTFP_BERT_HP {
public:
  IbdPhysics(Output& output, const EventRecord& record) : fOutput(output), fRecord(record) {
    SetDefaultCutValue(kProductionCut);
    auto parameters = G4EmParameters::Instance();
    parameters->SetPositronAtRestModelType(fSimplePositronium);
    parameters->Set3GammaAnnihilationOnFly(false);
  }

  void ConstructProcess() override {
    FTFP_BERT_HP::ConstructProcess();
    auto manager = G4Positron::Definition()->GetProcessManager();
    for (int i = 0; i < manager->GetProcessListLength(); ++i) {
      auto annihilation = dynamic_cast<G4eplusAnnihilation*>((*manager->GetProcessList())[i]);
      if (annihilation) {
        annihilation->SetEmModel(new CheckedTwoGamma(fOutput, fRecord));
        return;
      }
    }
    throw std::runtime_error("Missing positron annihilation process");
  }

private:
  Output& fOutput;
  const EventRecord& fRecord;
};

bool IsCapture(const G4VProcess* process) {
  return process && process->GetProcessSubType() == fCapture;
}

bool IsAnnihilation(const G4VProcess* process) {
  return process && process->GetProcessSubType() == fAnnihilation;
}

class EventAction final : public G4UserEventAction {
public:
  EventAction(EventRecord& record, Output& output) : fRecord(record), fOutput(output) {}

  void BeginOfEventAction(const G4Event* event) override {
    fRecord = EventRecord{};
    fRecord.id = event->GetEventID();
  }

  void EndOfEventAction(const G4Event* event) override {
    if (event->IsAborted() || fRecord.id != fOutput.fCompleted || event->GetNumberOfPrimaryVertex() != 1) {
      throw std::runtime_error("Missing completed event");
    }
    const auto vertex = event->GetPrimaryVertex();
    const auto position = vertex->GetPosition() / mm;
    for (int i = 0; i < vertex->GetNumberOfParticle(); ++i) {
      const auto primary = vertex->GetPrimary(i);
      const Origin origin = primary->GetPDGcode() == -11 ? kPositron : kNeutron;
      const auto direction = primary->GetMomentumDirection();
      fOutput.fPrimaries << fRecord.id << ',' << kOriginNames[origin] << ',' << primary->GetKineticEnergy() / MeV
                         << ',' << position.x() << ',' << position.y() << ',' << position.z() << ','
                         << direction.x() << ',' << direction.y() << ',' << direction.z() << '\n';
      const auto& fate = fRecord.fates[origin];
      if (!fate.outcome) throw std::runtime_error("A primary has no recorded end");
      auto& out = fOutput.fFates;
      out << fRecord.id << ',' << kOriginNames[origin] << ',' << fate.trackId << ',' << fate.outcome << ','
          << fate.volume << ',' << fate.process << ',' << fate.time / microsecond << ',' << fate.energy / MeV
          << ',';
      if (fate.captureZ) out << fate.captureZ;
      out << ',';
      if (fate.captureA) out << fate.captureA;
      out << '\n';
    }
    ++fOutput.fCompleted;
  }

private:
  EventRecord& fRecord;
  Output& fOutput;
};

class TrackingAction final : public G4UserTrackingAction {
public:
  TrackingAction(EventRecord& record, Output& output) : fRecord(record), fOutput(output) {}

  void PreUserTrackingAction(const G4Track* track) override {
    const int id = track->GetTrackID(), parent = track->GetParentID();
    if (parent == 0) {
      const Origin origin = track->GetDefinition() == G4Positron::Definition() ? kPositron : kNeutron;
      if (fRecord.fates[origin].trackId) throw std::runtime_error("Two primaries of one kind");
      fRecord.fates[origin].trackId = id;
      fRecord.origin.emplace(id, origin);
      return;
    }
    const auto from = fRecord.origin.find(parent);
    if (from == fRecord.origin.end()) throw std::runtime_error("Secondary of an unknown track");
    fRecord.origin.emplace(id, from->second);
    if (parent == fRecord.fates[kNeutron].trackId && track->GetDefinition() == G4Gamma::Definition() &&
        IsCapture(track->GetCreatorProcess())) {
      fOutput.fCapturePhotons << fRecord.id << ',' << id << ',' << track->GetKineticEnergy() / MeV << '\n';
      fRecord.capturePhoton.emplace(id, id);
    } else if (const auto photon = fRecord.capturePhoton.find(parent); photon != fRecord.capturePhoton.end()) {
      fRecord.capturePhoton.emplace(id, photon->second);
    }
  }

private:
  EventRecord& fRecord;
  Output& fOutput;
};

class SteppingAction final : public G4UserSteppingAction {
public:
  SteppingAction(EventRecord& record, Output& output) : fRecord(record), fOutput(output) {}

  void UserSteppingAction(const G4Step* step) override {
    const auto track = step->GetTrack();
    const auto pre = step->GetPreStepPoint();
    const auto post = step->GetPostStepPoint();
    const auto& volume = pre->GetPhysicalVolume()->GetName();
    const int id = track->GetTrackID();
    const Origin origin = fRecord.origin.at(id);
    if (step->GetTotalEnergyDeposit() > 0 && (volume == "T0:L" || volume == "T0:R")) {
      fOutput.fDeposits << fOutput.fNextDeposit++ << ',' << fRecord.id << ',' << volume << ','
                        << post->GetGlobalTime() / microsecond << ',' << step->GetTotalEnergyDeposit() / MeV
                        << ',' << kOriginNames[origin] << ',';
      if (const auto photon = fRecord.capturePhoton.find(id); photon != fRecord.capturePhoton.end()) {
        fOutput.fDeposits << photon->second;
      }
      fOutput.fDeposits << '\n';
    }
    const auto status = track->GetTrackStatus();
    if (status != fStopAndKill && status != fKillTrackAndSecondaries) return;
    const auto process = post->GetProcessDefinedStep();
    const bool positron = track->GetDefinition() == G4Positron::Definition();
    const bool annihilated = positron && IsAnnihilation(process);
    const char* mode = post->GetStepStatus() == fAtRestDoItProc ? "rest" : "flight";
    if (annihilated) {
      for (auto photon : *step->GetSecondaryInCurrentStep()) {
        if (photon->GetDefinition() != G4Gamma::Definition() || !IsAnnihilation(photon->GetCreatorProcess())) continue;
        const auto u = photon->GetMomentumDirection();
        fOutput.fAnnihilations << fRecord.id << ',' << id << ',' << kOriginNames[origin] << ',' << mode << ','
                               << post->GetGlobalTime() / microsecond << ',' << volume << ','
                               << photon->GetKineticEnergy() / MeV << ',' << u.x() << ',' << u.y() << ','
                               << u.z() << '\n';
      }
    }
    const bool neutron = track->GetDefinition() == G4Neutron::Definition();
    const bool capture = neutron && IsCapture(process);
    int z = 0, a = 0;
    if (capture) {
      const auto hadronic = dynamic_cast<const G4HadronicProcess*>(process);
      if (!hadronic) throw std::runtime_error("Unexpected neutron capture process");
      const auto nucleus = hadronic->GetTargetNucleus();
      z = nucleus->GetZ_asInt();
      a = nucleus->GetA_asInt();
      if (z < 1 || a < z) throw std::runtime_error("Invalid capture nucleus");
      fOutput.fCaptures << fRecord.id << ',' << id << ',' << track->GetParentID() << ',' << volume << ','
                        << post->GetGlobalTime() / microsecond << ',' << pre->GetKineticEnergy() / MeV << ','
                        << z << ',' << a << '\n';
    }
    if (track->GetParentID() != 0) return;
    auto& fate = fRecord.fates[origin];
    fate.volume = volume;
    fate.process = process ? process->GetProcessName() : "";
    fate.time = post->GetGlobalTime();
    fate.energy = pre->GetKineticEnergy();
    if (post->GetStepStatus() == fWorldBoundary) {
      fate.outcome = "escaped";
    } else if (annihilated) {
      fate.outcome = mode;
    } else if (capture) {
      fate.outcome = "captured";
      fate.captureZ = z;
      fate.captureA = a;
    } else {
      fate.outcome = "stopped";
    }
  }

private:
  EventRecord& fRecord;
  Output& fOutput;
};

void CheckGeometry() {
  // Probe each boundary a millimetre inside and outside along the stack and across the face.
  std::vector<std::pair<G4ThreeVector, const char*>> probes;
  for (auto [x, name] : std::vector<std::pair<double, const char*>>{
           {-619, "World"}, {-617, "T0:L"}, {-39, "T0:L"}, {-37, "Target"}, {37, "Target"},
           {39, "T0:R"}, {617, "T0:R"}, {619, "World"}}) {
    probes.push_back({{x * mm, 0, 0}, name});
  }
  const double face = DetectorConstruction::FaceHalf;
  for (double sign : {-1.0, 1.0}) {
    probes.push_back({{0, sign * (face - 1 * mm), 0}, "Target"});
    probes.push_back({{0, sign * (face + 1 * mm), 0}, "World"});
    probes.push_back({{0, 0, sign * (face - 1 * mm)}, "Target"});
    probes.push_back({{0, 0, sign * (face + 1 * mm)}, "World"});
  }
  auto navigator = G4TransportationManager::GetTransportationManager()->GetNavigatorForTracking();
  for (const auto& [point, name] : probes) {
    auto volume = navigator->LocateGlobalPointAndSetup(point, nullptr, false);
    if (!volume || volume->GetName() != name) throw std::runtime_error("Geometry probe failed");
  }
}

void WriteProcesses(std::ostream& out, const G4ParticleDefinition* particle) {
  const auto manager = particle->GetProcessManager();
  const auto processes = manager->GetProcessList();
  out << '[';
  for (int i = 0; i < manager->GetProcessListLength(); ++i) {
    if (i) out << ", ";
    out << std::quoted((*processes)[i]->GetProcessName());
  }
  out << ']';
}

const G4Material& TargetMaterial() {
  auto material = G4Material::GetMaterial("CdCl2Solution", false);
  if (!material) throw std::runtime_error("The target material was not built");
  return *material;
}

int SingleIsotope(const G4Element& element) {
  return element.GetNumberOfIsotopes() == 1 ? (*element.GetIsotopeVector())[0]->GetN() : 0;
}

// Atoms per volume of the target, summed by atomic number.
std::map<int, double> AtomsByZ(const G4Material& material) {
  std::map<int, double> atoms;
  const auto density = material.GetVecNbOfAtomsPerVolume();
  for (std::size_t i = 0; i < material.GetNumberOfElements(); ++i) {
    atoms[static_cast<int>(material.GetElement(i)->GetZ())] += density[i];
  }
  return atoms;
}

double IsotopeAtoms(const G4Material& material, int z, int nucleons) {
  double atoms = 0;
  const auto density = material.GetVecNbOfAtomsPerVolume();
  for (std::size_t i = 0; i < material.GetNumberOfElements(); ++i) {
    const auto element = material.GetElement(i);
    if (static_cast<int>(element->GetZ()) == z && SingleIsotope(*element) == nucleons) atoms += density[i];
  }
  return atoms;
}

// Written only when CD113_SCALE is given: the target as the electromagnetic and the neutron
// processes see it, to compare a substituted target with its natural material.
void WriteTargetMaterial(const std::filesystem::path& path, double salt, double scale) {
  const auto& material = TargetMaterial();
  const auto composition = DetectorConstruction::Salt(salt, scale);
  const auto byZ = AtomsByZ(material);
  std::ofstream out;
  out.exceptions(std::ios::failbit | std::ios::badbit);
  out.open(path);
  out << std::setprecision(17) << "{\n  \"cd113_scale\": " << scale
      << ",\n  \"cdcl2_mass_fraction_natural\": " << salt
      << ",\n  \"cdcl2_mass_fraction\": " << composition.saltMassFraction
      << ",\n  \"density_g_cm3\": " << material.GetDensity() / (g / cm3)
      << ",\n  \"electron_density_per_cm3\": " << material.GetElectronDensity() * cm3
      << ",\n  \"total_atom_density_per_cm3\": " << material.GetTotNbOfAtomsPerVolume() * cm3
      << ",\n  \"radiation_length_mm\": " << material.GetRadlen() / mm
      << ",\n  \"nuclear_interaction_length_mm\": " << material.GetNuclearInterLength() / mm
      << ",\n  \"mean_excitation_energy_ev\": " << material.GetIonisation()->GetMeanExcitationEnergy() / eV
      << ",\n  \"atoms_per_cm3_by_z\": {";
  bool first = true;
  for (const auto& [z, atoms] : byZ) {
    out << (first ? "" : ", ") << '"' << z << "\": " << atoms * cm3;
    first = false;
  }
  const double hydrogen = byZ.count(1) ? byZ.at(1) : 0;
  out << "},\n  \"cd_per_h\": " << (byZ.count(48) ? byZ.at(48) : 0) / hydrogen
      << ",\n  \"cd113_per_h\": " << IsotopeAtoms(material, 48, 113) / hydrogen
      << ",\n  \"cadmium_abundances\": {";
  const auto& isotopes = *G4NistManager::Instance()->FindOrBuildElement("Cd")->GetIsotopeVector();
  for (std::size_t i = 0; i < isotopes.size(); ++i) {
    out << (i ? ", " : "") << '"' << isotopes[i]->GetN() << "\": " << composition.cadmiumAbundances[i];
  }
  out << "},\n  \"components\": [";
  const auto density = material.GetVecNbOfAtomsPerVolume();
  for (std::size_t i = 0; i < material.GetNumberOfElements(); ++i) {
    const auto element = material.GetElement(i);
    out << (i ? ",\n    " : "\n    ") << "{\"name\": " << std::quoted(element->GetName())
        << ", \"z\": " << static_cast<int>(element->GetZ()) << ", \"n\": " << SingleIsotope(*element)
        << ", \"a_g_per_mole\": " << element->GetA() / (g / mole)
        << ", \"mass_fraction\": " << material.GetFractionVector()[i]
        << ", \"atoms_per_cm3\": " << density[i] * cm3 << '}';
  }
  out << "\n  ]\n}\n";
  out.close();
}

void WriteConditions(const std::filesystem::path& path, int seed, int count, double salt, double scale) {
  const auto parameters = G4EmParameters::Instance();
  const auto composition = DetectorConstruction::Salt(salt, scale);
  std::ofstream out;
  out.exceptions(std::ios::failbit | std::ios::badbit);
  out.open(path);
  out << std::setprecision(17) << "{\n  \"study\": \"e07\",\n  \"seed\": " << seed << ",\n  \"completed\": " << count
      << ",\n  \"layout\": \"single_triad\",\n  \"world_half_mm\": " << DetectorConstruction::DefaultWorldHalf / mm
      << ",\n  \"cdcl2_mass_fraction\": " << salt
      << ",\n  \"solution_density_g_cm3\": " << composition.density / (g / cm3);
  if (scale == 1) {
    out << ",\n  \"cd_per_h\": " << DetectorConstruction::CadmiumPerHydrogen(salt)
        << ",\n  \"target_composition\": \"isotope_components\"";
  } else {
    // The natural mass fraction above names the material level; these are the actual target.
    const auto& material = TargetMaterial();
    const auto byZ = AtomsByZ(material);
    out << ",\n  \"cd_per_h\": " << byZ.at(48) / byZ.at(1)
        << ",\n  \"target_composition\": \"isotope_components\""
        << ",\n  \"cd113_scale\": " << scale
        << ",\n  \"cdcl2_mass_fraction_effective\": " << composition.saltMassFraction
        << ",\n  \"cd113_per_h\": " << IsotopeAtoms(material, 48, 113) / byZ.at(1);
  }
  out << ",\n  \"production_cut_mm\": " << kProductionCut / mm
      << ",\n  \"positron_at_rest_model\": " << static_cast<int>(parameters->PositronAtRestModelType())
      << ",\n  \"three_gamma_annihilation_on_fly\": " << (parameters->Use3GammaAnnihilationOnFly() ? "true" : "false")
      << ",\n  \"electron_mass_mev\": " << electron_mass_c2 / MeV
      << ",\n  \"geant4_version_code\": " << G4VERSION_NUMBER
      << ",\n  \"physics_list\": \"FTFP_BERT_HP\",\n  \"neutron_processes\": ";
  WriteProcesses(out, G4Neutron::Definition());
  out << ",\n  \"positron_processes\": ";
  WriteProcesses(out, G4Positron::Definition());
  out << "\n}\n";
  out.close();
}
}

int main(int argc, char** argv) {
  if (argc != 5 && argc != 6) {
    std::cerr << "Usage: cowan_reines_ibd SEED PRIMARIES_CSV NEW_OUTPUT_DIRECTORY CDCL2_MASS_FRACTION"
                 " [CD113_SCALE]\n";
    return 2;
  }
  try {
    const int seed = PositiveInteger(argv[1]);
    const auto events = ReadPrimaries(argv[2]);
    const double salt = Decimal(argv[4]);
    if (!(salt >= 0 && salt < 1)) throw std::runtime_error("CdCl2 mass fraction must be in [0, 1)");
    // CD113_SCALE (docs/e07_cd113_substitution_plan.md) keeps the material of the natural salt
    // at CDCL2_MASS_FRACTION and moves Cd-113 abundance to or from Cd-112.
    const bool scaled = argc == 6;
    const double scale = scaled ? Decimal(argv[5]) : 1.0;
    const int count = static_cast<int>(events.size());
    DetectorConstruction::Options options{DetectorConstruction::TargetComposition::IsotopeComponents, salt,
                                          DetectorConstruction::Layout::SingleTriad, 0,
                                          DetectorConstruction::DefaultWorldHalf, scale};
    auto detector = new DetectorConstruction(options);
    Output output(argv[3]);
    EventRecord record;
    CLHEP::MTwistEngine engine(seed);
    G4Random::setTheEngine(&engine);
    G4RunManager manager;
    manager.SetUserInitialization(detector);
    manager.SetUserInitialization(new IbdPhysics(output, record));
    manager.SetUserAction(new Source(events));
    manager.SetUserAction(new EventAction(record, output));
    manager.SetUserAction(new TrackingAction(record, output));
    manager.SetUserAction(new SteppingAction(record, output));
    manager.Initialize();
    CheckGeometry();
    manager.BeamOn(count);
    output.Finish(count);
    WriteConditions(std::filesystem::path(argv[3]) / "conditions.json", seed, count, salt, scale);
    if (scaled) WriteTargetMaterial(std::filesystem::path(argv[3]) / "target_material.json", salt, scale);
    std::cout << "Completed " << count << " events, seed " << seed << '\n';
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "IBD transport failed: " << error.what() << '\n';
    return 1;
  }
}
