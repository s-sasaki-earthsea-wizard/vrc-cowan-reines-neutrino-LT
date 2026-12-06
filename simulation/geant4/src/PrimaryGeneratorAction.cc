#include "PrimaryGeneratorAction.hh"
#include "DetectorConstruction.hh"

#include "G4Positron.hh"
#include "G4RandomDirection.hh"
#include "Randomize.hh"

PrimaryGeneratorAction::PrimaryGeneratorAction(bool atRest) : fAtRest(atRest) {
  fGun.SetParticleDefinition(G4Positron::Definition());
  fGun.SetParticleEnergy(atRest ? 0 : 2 * MeV);
}

void PrimaryGeneratorAction::GeneratePrimaries(G4Event* event) {
  G4ThreeVector position;
  if (!fAtRest) {
    auto sample = [](double half) { return half * (2 * G4UniformRand() - 1); };
    position.setX(sample(DetectorConstruction::TargetHalfX));
    position.setY(sample(DetectorConstruction::FaceHalf));
    position.setZ(sample(DetectorConstruction::FaceHalf));
  }
  fGun.SetParticlePosition(position);
  fGun.SetParticleMomentumDirection(G4RandomDirection());
  fGun.GeneratePrimaryVertex(event);
}
