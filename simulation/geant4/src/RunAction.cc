#include "RunAction.hh"

#include "G4PhysicalConstants.hh"
#include "G4Run.hh"
#include "G4SystemOfUnits.hh"
#include "G4Version.hh"
#include <iomanip>
#include <limits>
#include <stdexcept>

namespace {
constexpr double TimeUs(double time) { return time / us; }
constexpr double EnergyMev(double energy) { return energy / MeV; }
static_assert(TimeUs(1 * ns) == 0.001);
static_assert(EnergyMev(150 * keV) == 0.15);

void Open(std::ofstream& stream, const std::filesystem::path& path, const char* header) {
  stream.exceptions(std::ios::badbit | std::ios::failbit);
  stream.open(path);
  stream << std::setprecision(std::numeric_limits<double>::max_digits10) << header << '\n';
}
}

RunAction::RunAction(const std::filesystem::path& folder, int requested, long seed, bool atRest)
    : fFolder(folder), fRequested(requested), fSeed(seed), fAtRest(atRest) {
  if (!std::filesystem::create_directory(folder)) {
    throw std::runtime_error("Output directory already exists");
  }
  Open(fEvents, folder / "geant4_events.csv",
       "source_event_id,capture_status,capture_time_rel_us");
  Open(fDeposits, folder / "geant4_deposits.csv",
       "deposit_id,source_event_id,detector_id,time_rel_us,edep_mev,stage");
  Open(fDiagnostics, folder / "diagnostics.csv",
       "source_event_id,x_mm,y_mm,z_mm,ux,uy,uz,kinetic_mev,fate,end_volume,"
       "end_x_mm,end_y_mm,end_z_mm,target_mev,left_mev,right_mev,world_mev,escape_mev,"
       "left_ann_mev,left_other_mev,right_ann_mev,right_other_mev");
  Open(fPhotons, folder / "annihilation_photons.csv",
       "source_event_id,parent_id,mode,energy_mev,ux,uy,uz");
  Open(fFlights, folder / "flight_checks.csv",
       "source_event_id,kinetic_mev,energy_residual_mev,momentum_residual_mev_c");
}

void RunAction::EventComplete(int id) {
  if (id != fCompleted) throw std::runtime_error("Incomplete serial event sequence");
  fEvents << id << ",not_applicable,\n";
  ++fCompleted;
}

void RunAction::Deposit(int id, const G4String& volume, double time, double energy) {
  fDeposits << fNextDeposit++ << ',' << id << ',' << volume << ',' << TimeUs(time) << ','
            << EnergyMev(energy) << ",prompt\n";
}

void RunAction::EndOfRunAction(const G4Run* run) {
  fFinished = fCompleted == fRequested && run->GetNumberOfEvent() == fRequested;
}

void RunAction::Commit() {
  if (!fFinished) throw std::runtime_error("Transport did not finish all requested events");
  for (auto stream : {&fEvents, &fDeposits, &fDiagnostics, &fPhotons, &fFlights}) stream->close();
  std::ofstream meta;
  Open(meta, fFolder / "run.tmp", "{");
  meta << "\"model\":\"e05-v1\",\"geant4_version\":\"" << G4VERSION_NUMBER
       << "\",\"rng\":\"MTwistEngine\",\"seed\":" << fSeed
       << ",\"mode\":\"" << (fAtRest ? "rest" : "moving")
       << "\",\"requested\":" << fRequested << ",\"completed\":" << fCompleted
       << ",\"deposits\":" << fNextDeposit << ",\"electron_mass_mev\":"
       << electron_mass_c2/MeV << "}\n";
  meta.close();
  std::filesystem::rename(fFolder / "run.tmp", fFolder / "run.json");
}
