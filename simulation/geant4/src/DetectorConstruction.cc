#include "DetectorConstruction.hh"

#include "G4Box.hh"
#include "G4Isotope.hh"
#include "G4LogicalVolume.hh"
#include "G4Material.hh"
#include "G4NistManager.hh"
#include "G4PVPlacement.hh"
#include <stdexcept>

namespace {
void AddIsotopeComponents(G4Material& material, const G4Element& element, double massFraction) {
  const auto& isotopes = *element.GetIsotopeVector();
  const auto abundances = element.GetRelativeAbundanceVector();
  double meanMass = 0;
  for (std::size_t i = 0; i < isotopes.size(); ++i) {
    meanMass += abundances[i] * isotopes[i]->GetA();
  }
  if (meanMass <= 0) throw std::runtime_error("Expected natural isotope abundances");
  for (std::size_t i = 0; i < isotopes.size(); ++i) {
    auto isotope = isotopes[i];
    auto component = new G4Element(isotope->GetName(), element.GetSymbol(), 1);
    component->AddIsotope(isotope, 1.0);
    material.AddElement(component, massFraction * abundances[i] * isotope->GetA() / meanMass);
  }
}
}

DetectorConstruction::DetectorConstruction(TargetComposition composition, double saltMassFraction)
    : fComposition(composition), fSaltMassFraction(saltMassFraction) {
  // The negated comparison also rejects NaN.
  if (!(saltMassFraction >= 0 && saltMassFraction <= 0.5)) {
    throw std::runtime_error("CdCl2 mass fraction must be between 0 and 0.5");
  }
}

double DetectorConstruction::SolutionDensity(double saltMassFraction) {
  return WaterPartialDensity / (1 - saltMassFraction) * g/cm3;
}

double DetectorConstruction::CadmiumPerHydrogen(double saltMassFraction) {
  auto nist = G4NistManager::Instance();
  auto mass = [nist](const char* symbol) { return nist->FindOrBuildElement(symbol)->GetA(); };
  const double saltMoles = saltMassFraction / (mass("Cd") + 2 * mass("Cl"));
  const double waterMoles = (1 - saltMassFraction) / (2 * mass("H") + mass("O"));
  return saltMoles / (2 * waterMoles);
}

G4VPhysicalVolume* DetectorConstruction::Construct() {
  auto nist = G4NistManager::Instance();
  auto water = nist->FindOrBuildMaterial("G4_WATER");
  auto cd = nist->FindOrBuildElement("Cd");
  auto cl = nist->FindOrBuildElement("Cl");
  const double saltMass = cd->GetA() + 2 * cl->GetA();
  const bool useIsotopes = fComposition == TargetComposition::IsotopeComponents;
  const bool hasSalt = fSaltMassFraction > 0;
  const auto saltComponents = useIsotopes ? cd->GetNumberOfIsotopes() + cl->GetNumberOfIsotopes() : 2;
  auto solution = new G4Material("CdCl2Solution", SolutionDensity(fSaltMassFraction),
                                 hasSalt ? 1 + saltComponents : 1, kStateLiquid);
  solution->AddMaterial(water, 1 - fSaltMassFraction);
  const double cdFraction = fSaltMassFraction * cd->GetA() / saltMass;
  const double clFraction = fSaltMassFraction * 2 * cl->GetA() / saltMass;
  if (!hasSalt) {
    // Pure water: the target has no cadmium or chlorine component.
  } else if (useIsotopes) {
    // Geant4 11.4.3 HP capture takes the element-wide cross section from its data set.
    // One isotope per component weights the sampled target by its own cross section.
    AddIsotopeComponents(*solution, *cd, cdFraction);
    AddIsotopeComponents(*solution, *cl, clFraction);
  } else {
    solution->AddElement(cd, cdFraction);
    solution->AddElement(cl, clFraction);
  }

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
