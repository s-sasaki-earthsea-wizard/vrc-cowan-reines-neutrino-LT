#pragma once

#include "G4UserRunAction.hh"
#include "G4String.hh"
#include <filesystem>
#include <fstream>

class RunAction final : public G4UserRunAction {
public:
  RunAction(const std::filesystem::path& folder, int requested, long seed, bool atRest);
  void EndOfRunAction(const G4Run* run) override;
  void Commit();
  void EventComplete(int id);
  void Deposit(int id, const G4String& volume, double time, double energy);
  std::ofstream fDiagnostics, fPhotons, fFlights;

private:
  std::filesystem::path fFolder;
  int fRequested, fCompleted = 0;
  long fSeed, fNextDeposit = 0;
  bool fAtRest, fFinished = false;
  std::ofstream fEvents, fDeposits;
};
