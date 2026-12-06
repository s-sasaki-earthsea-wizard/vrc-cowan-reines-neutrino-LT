#include "DetectorConstruction.hh"
#include "PhysicsList.hh"
#include "PrimaryGeneratorAction.hh"
#include "ResponseActions.hh"
#include "RunAction.hh"

#include "CLHEP/Random/MTwistEngine.h"
#include "G4Navigator.hh"
#include "G4RunManager.hh"
#include "G4TransportationManager.hh"
#include "G4UImanager.hh"
#include "Randomize.hh"
#include <charconv>
#include <iostream>
#include <stdexcept>
#include <string_view>

namespace {
int PositiveInteger(std::string_view value) {
  int n = 0;
  auto result = std::from_chars(value.data(), value.data() + value.size(), n);
  if (result.ec != std::errc{} || result.ptr != value.data() + value.size() || n <= 0) {
    throw std::runtime_error("Expected a positive 32-bit integer");
  }
  return n;
}

void CheckGeometry() {
  auto navigator = G4TransportationManager::GetTransportationManager()->GetNavigatorForTracking();
  const std::pair<double, const char*> probes[] = {
      {-700, "World"}, {-39, "T0:L"}, {-37, "Target"}, {0, "Target"},
      {37, "Target"}, {39, "T0:R"}, {700, "World"}};
  for (auto [x, name] : probes) {
    auto volume = navigator->LocateGlobalPointAndSetup({x*mm, 0, 0}, nullptr, false);
    if (!volume || volume->GetName() != name) throw std::runtime_error("Geometry probe failed");
  }
}
}

int main(int argc, char** argv) {
  if (argc != 5) {
    std::cerr << "Usage: cowan_reines_sim rest|moving SEED EVENTS NEW_OUTPUT_DIRECTORY\n";
    return 2;
  }
  try {
    const std::string mode = argv[1];
    if (mode != "moving" && mode != "rest") throw std::runtime_error("Invalid source mode");
    int seed = PositiveInteger(argv[2]), count = PositiveInteger(argv[3]);
    CLHEP::MTwistEngine engine(seed);
    G4Random::setTheEngine(&engine);
    G4RunManager manager;
    manager.SetUserInitialization(new DetectorConstruction());
    auto physics = new PhysicsList();
    manager.SetUserInitialization(physics);
    auto output = new RunAction(argv[4], count, seed, mode == "rest");
    manager.SetUserAction(output);
    physics->SetOutput(*output);
    manager.SetUserAction(new PrimaryGeneratorAction(mode == "rest"));
    auto events = new EventAction(*output);
    manager.SetUserAction(events);
    manager.SetUserAction(new SteppingAction(events->fResponse, *output));
    manager.SetUserAction(new TrackingAction(events->fResponse));
    if (G4UImanager::GetUIpointer()->ApplyCommand("/control/execute " E05_MACRO) != 0) {
      throw std::runtime_error("Initialization macro failed");
    }
    CheckGeometry();
    manager.BeamOn(count);
    output->Commit();
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "E05 transport failed: " << error.what() << '\n';
    return 1;
  }
}
