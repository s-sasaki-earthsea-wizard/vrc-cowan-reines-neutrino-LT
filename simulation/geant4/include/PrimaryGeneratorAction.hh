#pragma once

#include "G4ParticleGun.hh"
#include "G4VUserPrimaryGeneratorAction.hh"

class PrimaryGeneratorAction final : public G4VUserPrimaryGeneratorAction {
public:
  explicit PrimaryGeneratorAction(bool atRest);
  void GeneratePrimaries(G4Event* event) override;
private:
  bool fAtRest;
  G4ParticleGun fGun{1};
};
