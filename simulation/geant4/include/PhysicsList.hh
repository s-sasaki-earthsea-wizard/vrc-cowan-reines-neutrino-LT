#pragma once

#include "G4VModularPhysicsList.hh"

class RunAction;
class PhysicsList final : public G4VModularPhysicsList {
public:
  PhysicsList();
  void SetOutput(RunAction& output) { fOutput = &output; }
  void ConstructProcess() override;
private:
  RunAction* fOutput = nullptr;
};
