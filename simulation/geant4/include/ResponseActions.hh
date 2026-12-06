#pragma once

#include "G4ThreeVector.hh"
#include "G4UserEventAction.hh"
#include "G4UserSteppingAction.hh"
#include "G4UserTrackingAction.hh"
#include <array>
#include <unordered_set>

class RunAction;
struct Response {
  int id = -1;
  std::array<double, 4> edep{};
  std::array<double, 2> annihilation{}, other{};
  double escaped = 0;
  G4String fate, endVolume;
  G4ThreeVector end;
  std::unordered_set<int> annihilationTracks;
};

class EventAction final : public G4UserEventAction {
public:
  explicit EventAction(RunAction& output) : fOutput(output) {}
  void BeginOfEventAction(const G4Event* event) override;
  void EndOfEventAction(const G4Event* event) override;
  Response fResponse;
private:
  RunAction& fOutput;
};

class TrackingAction final : public G4UserTrackingAction {
public:
  explicit TrackingAction(Response& response) : fEvent(response) {}
  void PreUserTrackingAction(const G4Track* track) override;
private:
  Response& fEvent;
};

class SteppingAction final : public G4UserSteppingAction {
public:
  SteppingAction(Response& response, RunAction& output) : fEvent(response), fOutput(output) {}
  void UserSteppingAction(const G4Step* step) override;
private:
  Response& fEvent;
  RunAction& fOutput;
};
