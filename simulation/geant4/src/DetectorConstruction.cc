#include "DetectorConstruction.hh"

#include "G4Box.hh"
#include "G4LogicalVolume.hh"
#include "G4Material.hh"
#include "G4NistManager.hh"
#include "G4PVPlacement.hh"
#include <stdexcept>

G4VPhysicalVolume* DetectorConstruction::Construct() {
  auto nist = G4NistManager::Instance();
  auto water = nist->FindOrBuildMaterial("G4_WATER");
  auto cd = nist->FindOrBuildElement("Cd");
  auto cl = nist->FindOrBuildElement("Cl");
  const double saltMass = cd->GetA() + 2 * cl->GetA();
  auto solution = new G4Material("CdCl2Solution", 1.00 * g/cm3, 3, kStateLiquid);
  solution->AddMaterial(water, 0.995);
  solution->AddElement(cd, 0.005 * cd->GetA() / saltMass);
  solution->AddElement(cl, 0.005 * 2 * cl->GetA() / saltMass);

  auto world = new G4LogicalVolume(new G4Box("World", m, m, m),
      nist->FindOrBuildMaterial("G4_AIR"), "World");
  auto outer = new G4PVPlacement(nullptr, {}, world, "World", nullptr, false, 0);
  auto target = new G4LogicalVolume(new G4Box("Target", TargetHalfX, FaceHalf, FaceHalf),
      solution, "Target");
  auto tank = new G4LogicalVolume(new G4Box("Tank", TankHalfX, FaceHalf, FaceHalf),
      nist->FindOrBuildMaterial("G4_XYLENE"), "Tank");
  auto place = [&](G4LogicalVolume* volume, const char* name, double x, int copy) {
    auto pv = new G4PVPlacement(nullptr, {x, 0, 0}, volume, name, world, false, copy);
    if (pv->CheckOverlaps(1000, 0, true)) {
      throw std::runtime_error("Detector volume overlap: " + G4String(name));
    }
    return pv;
  };
  place(target, "Target", 0, 0);
  place(tank, "T0:L", -(TargetHalfX + TankHalfX), 0);
  place(tank, "T0:R", TargetHalfX + TankHalfX, 1);
  return outer;
}
