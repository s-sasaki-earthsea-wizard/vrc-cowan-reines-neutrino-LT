#include "ResponseActions.hh"
#include "RunAction.hh"

#include "G4EmProcessSubType.hh"
#include "G4Event.hh"
#include "G4Gamma.hh"
#include "G4PhysicalConstants.hh"
#include "G4Positron.hh"
#include "G4Step.hh"
#include "G4SystemOfUnits.hh"
#include "G4VProcess.hh"
#include <stdexcept>

namespace {
bool Annihilation(const G4VProcess* process) {
  return process && process->GetProcessSubType() == fAnnihilation;
}

void WriteVector(std::ostream& stream, const G4ThreeVector& vector) {
  stream << ',' << vector.x() << ',' << vector.y() << ',' << vector.z();
}
}

void EventAction::BeginOfEventAction(const G4Event* event) {
  fResponse = Response{};
  fResponse.id = event->GetEventID();
}

void EventAction::EndOfEventAction(const G4Event* event) {
  if (event->IsAborted() || fResponse.fate.empty() || event->GetNumberOfPrimaryVertex() != 1) {
    throw std::runtime_error("Missing completed primary");
  }
  auto vertex = event->GetPrimaryVertex();
  auto primary = vertex->GetPrimary();
  if (vertex->GetNumberOfParticle() != 1 || primary->GetPDGcode() != -11) {
    throw std::runtime_error("Expected one primary positron");
  }
  auto& out = fOutput.fDiagnostics;
  out << fResponse.id;
  WriteVector(out, vertex->GetPosition()/mm);
  WriteVector(out, primary->GetMomentumDirection());
  out << ',' << primary->GetKineticEnergy()/MeV << ',' << fResponse.fate << ',' << fResponse.endVolume;
  WriteVector(out, fResponse.end/mm);
  for (double energy : fResponse.edep) out << ',' << energy/MeV;
  out << ',' << fResponse.escaped/MeV;
  for (int i = 0; i < 2; ++i) {
    out << ',' << fResponse.annihilation[i]/MeV << ',' << fResponse.other[i]/MeV;
  }
  out << '\n';
  fOutput.EventComplete(fResponse.id);
}

void TrackingAction::PreUserTrackingAction(const G4Track* track) {
  if (Annihilation(track->GetCreatorProcess()) ||
      fEvent.annihilationTracks.count(track->GetParentID())) {
    fEvent.annihilationTracks.insert(track->GetTrackID());
  }
}

void SteppingAction::UserSteppingAction(const G4Step* step) {
  auto track = step->GetTrack();
  auto post = step->GetPostStepPoint();
  const auto& volume = step->GetPreStepPoint()->GetPhysicalVolume()->GetName();
  const bool left = volume == "T0:L", right = volume == "T0:R";
  double energy = step->GetTotalEnergyDeposit();
  if (energy > 0) {
    int index = left ? 1 : right ? 2 : volume == "Target" ? 0 : 3;
    fEvent.edep[index] += energy;
    if (left || right) {
      fOutput.Deposit(fEvent.id, volume, post->GetGlobalTime(), energy);
      auto& sums = fEvent.annihilationTracks.count(track->GetTrackID())
                       ? fEvent.annihilation : fEvent.other;
      sums[right ? 1 : 0] += energy;
    }
  }
  bool escaping = post->GetStepStatus() == fWorldBoundary;
  if (escaping) {
    fEvent.escaped += post->GetKineticEnergy();
    if (track->GetDefinition() == G4Positron::Definition()) fEvent.escaped += 2 * electron_mass_c2;
  }
  bool annihilated = Annihilation(post->GetProcessDefinedStep()) &&
                     track->GetTrackStatus() == fStopAndKill;
  const char* mode = post->GetStepStatus() == fAtRestDoItProc ? "rest" : "flight";
  if (annihilated) {
    for (auto photon : *step->GetSecondaryInCurrentStep()) {
      if (photon->GetDefinition() != G4Gamma::Definition() || !Annihilation(photon->GetCreatorProcess())) continue;
      auto& out = fOutput.fPhotons;
      out << fEvent.id << ',' << track->GetTrackID() << ',' << mode << ',' << photon->GetKineticEnergy()/MeV;
      WriteVector(out, photon->GetMomentumDirection());
      out << '\n';
    }
  }
  if (track->GetParentID() == 0 && (escaping || annihilated)) {
    fEvent.fate = escaping ? "escaped" : mode;
    fEvent.end = post->GetPosition();
    fEvent.endVolume = volume;
  }
}
