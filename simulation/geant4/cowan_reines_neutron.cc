#include "DetectorConstruction.hh"

#include "CLHEP/Random/MTwistEngine.h"
#include "FTFP_BERT_HP.hh"
#include "G4Event.hh"
#include "G4Gamma.hh"
#include "G4HadronicProcess.hh"
#include "G4HadronicProcessType.hh"
#include "G4Neutron.hh"
#include "G4ParticleGun.hh"
#include "G4ProcessManager.hh"
#include "G4RandomDirection.hh"
#include "G4RunManager.hh"
#include "G4Step.hh"
#include "G4UserEventAction.hh"
#include "G4UserSteppingAction.hh"
#include "G4UserTrackingAction.hh"
#include "G4VUserPrimaryGeneratorAction.hh"
#include "G4Version.hh"
#include "Randomize.hh"

#include <charconv>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string_view>
#include <unordered_map>

namespace {
constexpr double kNeutronEnergy = 10 * keV;
constexpr double kProductionCut = 0.1 * mm;

int PositiveInteger(std::string_view value) {
  int number = 0;
  auto result = std::from_chars(value.data(), value.data() + value.size(), number);
  if (result.ec != std::errc{} || result.ptr != value.data() + value.size() || number <= 0) {
    throw std::runtime_error("Expected a positive 32-bit integer");
  }
  return number;
}

double SaltMassFraction(std::string_view value) {
  double number = 0;
  auto result = std::from_chars(value.data(), value.data() + value.size(), number);
  if (result.ec != std::errc{} || result.ptr != value.data() + value.size()) {
    throw std::runtime_error("Expected a decimal CdCl2 mass fraction");
  }
  return number;
}

class NeutronSource final : public G4VUserPrimaryGeneratorAction {
public:
  NeutronSource() {
    fGun.SetParticleDefinition(G4Neutron::Definition());
    fGun.SetParticleEnergy(kNeutronEnergy);
  }

  void GeneratePrimaries(G4Event* event) override {
    auto sample = [](double half) { return half * (2 * G4UniformRand() - 1); };
    fGun.SetParticlePosition({sample(DetectorConstruction::TargetHalfX),
                              sample(DetectorConstruction::FaceHalf),
                              sample(DetectorConstruction::FaceHalf)});
    fGun.SetParticleMomentumDirection(G4RandomDirection());
    fGun.GeneratePrimaryVertex(event);
  }

private:
  G4ParticleGun fGun{1};
};

struct Output {
  explicit Output(const std::filesystem::path& directory) {
    if (!std::filesystem::create_directory(directory)) {
      throw std::runtime_error("Output directory already exists");
    }
    Open(events, directory / "events.csv",
         "event_id,outcome,volume,process,time_us,pre_end_neutron_energy_mev,capture_z,capture_a");
    Open(photons, directory / "capture_photons.csv", "event_id,track_id,energy_mev");
    Open(deposits, directory / "detector_deposits.csv",
         "deposit_id,event_id,detector_id,time_us,energy_mev");
    Open(origins, directory / "capture_deposit_ids.csv", "deposit_id,photon_track_id");
  }

  void Finish(int requested) {
    if (completed != requested) throw std::runtime_error("Transport completed an unexpected event count");
    for (auto stream : {&events, &photons, &deposits, &origins}) stream->close();
  }

  std::ofstream events, photons, deposits, origins;
  int completed = 0;
  long long nextDepositId = 0;

private:
  static void Open(std::ofstream& stream, const std::filesystem::path& path, const char* header) {
    stream.exceptions(std::ios::failbit | std::ios::badbit);
    stream.open(path);
    stream << std::setprecision(17) << header << '\n';
  }
};

struct Response {
  int id = -1;
  int primaryId = -1;
  const char* outcome = nullptr;
  G4String volume, process;
  double time = 0, energy = 0;
  int captureZ = 0, captureA = 0;
  std::unordered_map<int, int> photonLineage;
};

bool IsCapture(const G4VProcess* process) {
  return process && process->GetProcessSubType() == fCapture;
}

class EventAction final : public G4UserEventAction {
public:
  EventAction(Response& response, Output& output) : fResponse(response), fOutput(output) {}

  void BeginOfEventAction(const G4Event* event) override {
    fResponse = Response{};
    fResponse.id = event->GetEventID();
  }

  void EndOfEventAction(const G4Event* event) override {
    if (event->IsAborted() || !fResponse.outcome || fResponse.id != fOutput.completed) {
      throw std::runtime_error("Missing completed primary neutron");
    }
    auto& out = fOutput.events;
    out << fResponse.id << ',' << fResponse.outcome << ',' << fResponse.volume << ','
        << fResponse.process << ',' << fResponse.time / microsecond << ','
        << fResponse.energy / MeV << ',';
    if (fResponse.captureZ) out << fResponse.captureZ;
    out << ',';
    if (fResponse.captureA) out << fResponse.captureA;
    out << '\n';
    ++fOutput.completed;
  }

private:
  Response& fResponse;
  Output& fOutput;
};

class TrackingAction final : public G4UserTrackingAction {
public:
  TrackingAction(Response& response, Output& output) : fResponse(response), fOutput(output) {}

  void PreUserTrackingAction(const G4Track* track) override {
    if (track->GetParentID() == 0) {
      fResponse.primaryId = track->GetTrackID();
      return;
    }
    if (track->GetParentID() == fResponse.primaryId &&
        track->GetDefinition() == G4Gamma::Definition() && IsCapture(track->GetCreatorProcess())) {
      fOutput.photons << fResponse.id << ',' << track->GetTrackID() << ','
                      << track->GetKineticEnergy() / MeV << '\n';
      fResponse.photonLineage.emplace(track->GetTrackID(), track->GetTrackID());
    } else if (const auto parent = fResponse.photonLineage.find(track->GetParentID());
               parent != fResponse.photonLineage.end()) {
      fResponse.photonLineage.emplace(track->GetTrackID(), parent->second);
    }
  }

private:
  Response& fResponse;
  Output& fOutput;
};

class SteppingAction final : public G4UserSteppingAction {
public:
  SteppingAction(Response& response, Output& output) : fResponse(response), fOutput(output) {}

  void UserSteppingAction(const G4Step* step) override {
    const auto track = step->GetTrack();
    const auto pre = step->GetPreStepPoint();
    const auto post = step->GetPostStepPoint();
    const auto& volume = pre->GetPhysicalVolume()->GetName();
    if (step->GetTotalEnergyDeposit() > 0 && (volume == "T0:L" || volume == "T0:R")) {
      const auto id = fOutput.nextDepositId++;
      fOutput.deposits << id << ',' << fResponse.id << ',' << volume << ','
                       << post->GetGlobalTime() / microsecond << ','
                       << step->GetTotalEnergyDeposit() / MeV << '\n';
      const auto origin = fResponse.photonLineage.find(track->GetTrackID());
      if (origin != fResponse.photonLineage.end()) {
        fOutput.origins << id << ',' << origin->second << '\n';
      }
    }
    if (track->GetTrackID() != fResponse.primaryId ||
        (track->GetTrackStatus() != fStopAndKill && track->GetTrackStatus() != fKillTrackAndSecondaries)) {
      return;
    }
    const auto process = post->GetProcessDefinedStep();
    fResponse.volume = volume;
    fResponse.process = process ? process->GetProcessName() : "";
    fResponse.time = post->GetGlobalTime();
    fResponse.energy = pre->GetKineticEnergy();
    if (IsCapture(process)) {
      const auto hadronic = dynamic_cast<const G4HadronicProcess*>(process);
      if (!hadronic) throw std::runtime_error("Unexpected neutron capture process");
      const auto nucleus = hadronic->GetTargetNucleus();
      fResponse.captureZ = nucleus->GetZ_asInt();
      fResponse.captureA = nucleus->GetA_asInt();
      if (fResponse.captureZ < 1 || fResponse.captureA < fResponse.captureZ) {
        throw std::runtime_error("Invalid capture nucleus");
      }
      fResponse.outcome = "captured";
    } else {
      fResponse.outcome = post->GetStepStatus() == fWorldBoundary ? "escaped" : "stopped";
    }
  }

private:
  Response& fResponse;
  Output& fOutput;
};

DetectorConstruction::TargetComposition Composition(std::string_view value) {
  // "isotopes" is the E06/E10 workaround; "natural" registers natural Cd and Cl as single
  // elements, which exposes the Geant4 11.4.3 HP capture isotope selection (Bugzilla 2782).
  if (value == "isotopes") return DetectorConstruction::TargetComposition::IsotopeComponents;
  if (value == "natural") return DetectorConstruction::TargetComposition::NaturalElements;
  throw std::runtime_error("Expected target composition 'isotopes' or 'natural'");
}

void WriteConditions(const std::filesystem::path& path, int seed, int count, double saltMassFraction,
                     DetectorConstruction::TargetComposition composition) {
  std::ofstream out;
  out.exceptions(std::ios::failbit | std::ios::badbit);
  out.open(path);
  out << std::setprecision(17) << "{\n  \"seed\": " << seed << ",\n  \"completed\": " << count
      << ",\n  \"energy_keV\": " << kNeutronEnergy / keV
      << ",\n  \"production_cut_mm\": " << kProductionCut / mm
      << ",\n  \"cdcl2_mass_fraction\": " << saltMassFraction
      << ",\n  \"solution_density_g_cm3\": "
      << DetectorConstruction::SolutionDensity(saltMassFraction) / (g / cm3)
      << ",\n  \"cd_per_h\": " << DetectorConstruction::CadmiumPerHydrogen(saltMassFraction);
  // Only the non-default composition is recorded, so default runs keep their E06/E10 bytes.
  if (composition == DetectorConstruction::TargetComposition::NaturalElements) {
    out << ",\n  \"target_composition\": \"natural_elements\"";
  }
  out << ",\n  \"geant4_version_code\": " << G4VERSION_NUMBER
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
}

int main(int argc, char** argv) {
  if (argc < 4 || argc > 6) {
    std::cerr << "Usage: cowan_reines_neutron SEED EVENTS NEW_OUTPUT_DIRECTORY "
                 "[CDCL2_MASS_FRACTION [isotopes|natural]]\n";
    return 2;
  }
  try {
    const int seed = PositiveInteger(argv[1]), count = PositiveInteger(argv[2]);
    const double saltMassFraction =
        argc >= 5 ? SaltMassFraction(argv[4]) : DetectorConstruction::DefaultSaltMassFraction;
    const auto composition =
        argc == 6 ? Composition(argv[5]) : DetectorConstruction::TargetComposition::IsotopeComponents;
    auto detector = new DetectorConstruction(composition, saltMassFraction);
    Output output(argv[3]);
    Response response;
    CLHEP::MTwistEngine engine(seed);
    G4Random::setTheEngine(&engine);
    G4RunManager manager;
    manager.SetUserInitialization(detector);
    auto physics = new FTFP_BERT_HP();
    physics->SetDefaultCutValue(kProductionCut);
    manager.SetUserInitialization(physics);
    manager.SetUserAction(new NeutronSource());
    manager.SetUserAction(new EventAction(response, output));
    manager.SetUserAction(new SteppingAction(response, output));
    manager.SetUserAction(new TrackingAction(response, output));
    manager.Initialize();
    manager.BeamOn(count);
    output.Finish(count);
    WriteConditions(std::filesystem::path(argv[3]) / "conditions.json", seed, count, saltMassFraction,
                    composition);
    std::cout << "Completed " << count << " events, seed " << seed << '\n';
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "Neutron transport failed: " << error.what() << '\n';
    return 1;
  }
}
