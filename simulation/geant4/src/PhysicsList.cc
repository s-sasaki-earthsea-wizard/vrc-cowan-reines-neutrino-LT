#include "PhysicsList.hh"
#include "RunAction.hh"

#include "G4DynamicParticle.hh"
#include "G4EmParameters.hh"
#include "G4EmStandardPhysics.hh"
#include "G4Event.hh"
#include "G4PhysicalConstants.hh"
#include "G4Positron.hh"
#include "G4ProcessManager.hh"
#include "G4RunManager.hh"
#include "G4SystemOfUnits.hh"
#include "G4eeToTwoGammaModel.hh"
#include "G4eplusAnnihilation.hh"
#include <stdexcept>

namespace {
// Read the incoming four-momentum after continuous slowing and scattering.
class CheckedTwoGamma final : public G4eeToTwoGammaModel {
public:
  explicit CheckedTwoGamma(RunAction& output) : fOutput(output) {}
  void SampleSecondaries(std::vector<G4DynamicParticle*>* particles,
                         const G4MaterialCutsCouple* couple, const G4DynamicParticle* incoming,
                         double minEnergy, double maxEnergy) override {
    auto start = particles->size();
    G4eeToTwoGammaModel::SampleSecondaries(particles, couple, incoming, minEnergy, maxEnergy);
    if (particles->size() != start + 2) throw std::runtime_error("Expected two annihilation photons");
    auto a = (*particles)[start], b = (*particles)[start + 1];
    double residual = a->GetTotalEnergy() + b->GetTotalEnergy() - incoming->GetTotalEnergy() - electron_mass_c2;
    auto momentum = a->GetMomentum() + b->GetMomentum() - incoming->GetMomentum();
    fOutput.fFlights << G4RunManager::GetRunManager()->GetCurrentEvent()->GetEventID()
                     << ',' << incoming->GetKineticEnergy()/MeV << ',' << residual/MeV
                     << ',' << momentum.mag()/MeV << '\n';
  }
private:
  RunAction& fOutput;
};
}

PhysicsList::PhysicsList() {
  SetDefaultCutValue(0.1 * mm);
  RegisterPhysics(new G4EmStandardPhysics());
  auto parameters = G4EmParameters::Instance();
  parameters->SetPositronAtRestModelType(fSimplePositronium);
  parameters->Set3GammaAnnihilationOnFly(false);
}

void PhysicsList::ConstructProcess() {
  G4VModularPhysicsList::ConstructProcess();
  auto manager = G4Positron::Definition()->GetProcessManager();
  for (int i = 0; i < manager->GetProcessListLength(); ++i) {
    auto annihilation = dynamic_cast<G4eplusAnnihilation*>((*manager->GetProcessList())[i]);
    if (annihilation && fOutput) {
      annihilation->SetEmModel(new CheckedTwoGamma(*fOutput));
      return;
    }
  }
  throw std::runtime_error("Missing positron annihilation process");
}
