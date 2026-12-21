#include "DetectorConstruction.hh"

#include "G4Box.hh"
#include "G4Isotope.hh"
#include "G4LogicalVolume.hh"
#include "G4Material.hh"
#include "G4NistManager.hh"
#include "G4PVPlacement.hh"
#include <cmath>
#include <stdexcept>

namespace {
std::vector<double> NaturalAbundances(const G4Element& element) {
  const auto abundances = element.GetRelativeAbundanceVector();
  return {abundances, abundances + element.GetNumberOfIsotopes()};
}

void AddIsotopeComponents(G4Material& material, const G4Element& element, double massFraction,
                          const std::vector<double>& abundances) {
  const auto& isotopes = *element.GetIsotopeVector();
  if (abundances.size() != isotopes.size()) throw std::runtime_error("One abundance per isotope expected");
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

// Mass per atom of an element with these relative abundances.
double MolarMass(const G4Element& element, const std::vector<double>& abundances) {
  const auto& isotopes = *element.GetIsotopeVector();
  double weights = 0, mass = 0;
  for (std::size_t i = 0; i < isotopes.size(); ++i) {
    weights += abundances[i];
    mass += abundances[i] * isotopes[i]->GetA();
  }
  return mass / weights;
}

std::size_t IsotopeIndex(const G4Element& element, int nucleons) {
  const auto& isotopes = *element.GetIsotopeVector();
  for (std::size_t i = 0; i < isotopes.size(); ++i) {
    if (isotopes[i]->GetN() == nucleons) return i;
  }
  throw std::runtime_error("Isotope not in the element");
}
}

DetectorConstruction::DetectorConstruction(TargetComposition composition, double saltMassFraction)
    : DetectorConstruction(Options{composition, saltMassFraction, Layout::SingleTriad, 0,
                                   DefaultWorldHalf}) {}

DetectorConstruction::DetectorConstruction(const Options& options) : fOptions(options) {
  // The negated comparisons also reject NaN.
  if (!(options.saltMassFraction >= 0 && options.saltMassFraction <= 0.5)) {
    throw std::runtime_error("CdCl2 mass fraction must be between 0 and 0.5");
  }
  if (!(options.cd113Scale >= 0 && std::isfinite(options.cd113Scale))) {
    throw std::runtime_error("The Cd-113 scale must be finite and nonnegative");
  }
  if (options.cd113Scale != 1 && (options.composition != TargetComposition::IsotopeComponents ||
                                  !(options.saltMassFraction > 0))) {
    throw std::runtime_error("A Cd-113 scale needs CdCl2 registered by isotope");
  }
  if (!(options.shieldThickness >= 0) ||
      (options.shieldThickness > 0 && options.layout != Layout::SingleTriad)) {
    throw std::runtime_error("A shield needs a single triad and a nonnegative thickness");
  }
  const double reach = options.layout == Layout::SingleTriad ? SingleTriadHalfX : TwoTriadHalfX;
  if (!(options.worldHalf > reach && options.worldHalf > FaceHalf + options.shieldThickness)) {
    throw std::runtime_error("The world does not contain the detector and shield");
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

DetectorConstruction::SaltComposition DetectorConstruction::Salt(double naturalSaltMassFraction,
                                                                double cd113Scale) {
  auto nist = G4NistManager::Instance();
  auto cd = nist->FindOrBuildElement("Cd");
  auto cl = nist->FindOrBuildElement("Cl");
  const double natural = naturalSaltMassFraction;
  const double saltMass = cd->GetA() + 2 * cl->GetA();
  SaltComposition salt{natural, natural * cd->GetA() / saltMass, natural * 2 * cl->GetA() / saltMass,
                       SolutionDensity(natural), NaturalAbundances(*cd)};
  if (cd113Scale == 1) return salt;
  if (!(cd113Scale >= 0 && std::isfinite(cd113Scale) && natural > 0)) {
    throw std::runtime_error("A Cd-113 scale needs CdCl2 and a finite nonnegative factor");
  }
  auto& abundances = salt.cadmiumAbundances;
  const auto i112 = IsotopeIndex(*cd, 112), i113 = IsotopeIndex(*cd, 113);
  const double natural113 = abundances[i113];
  abundances[i113] = cd113Scale * natural113;
  abundances[i112] -= (cd113Scale - 1) * natural113;
  if (!(abundances[i112] >= 0)) throw std::runtime_error("Not enough Cd-112 for this Cd-113 scale");
  // Keep the Cd and Cl atoms per unit mass of water, and the water partial density.
  const double ratio = MolarMass(*cd, abundances) / MolarMass(*cd, NaturalAbundances(*cd));
  const double perWater = (salt.cadmiumMassFraction * ratio + salt.chlorineMassFraction) / (1 - natural);
  const double fraction = perWater / (1 + perWater);
  salt.cadmiumMassFraction = (1 - fraction) * salt.cadmiumMassFraction * ratio / (1 - natural);
  salt.chlorineMassFraction = (1 - fraction) * salt.chlorineMassFraction / (1 - natural);
  salt.saltMassFraction = fraction;
  salt.density = SolutionDensity(fraction);
  return salt;
}

G4VPhysicalVolume* DetectorConstruction::Construct() {
  auto nist = G4NistManager::Instance();
  auto water = nist->FindOrBuildMaterial("G4_WATER");
  auto cd = nist->FindOrBuildElement("Cd");
  auto cl = nist->FindOrBuildElement("Cl");
  const auto salt = Salt(fOptions.saltMassFraction, fOptions.cd113Scale);
  const double saltFraction = salt.saltMassFraction;
  const bool useIsotopes = fOptions.composition == TargetComposition::IsotopeComponents;
  const bool hasSalt = saltFraction > 0;
  const auto saltComponents = useIsotopes ? cd->GetNumberOfIsotopes() + cl->GetNumberOfIsotopes() : 2;
  auto solution = new G4Material("CdCl2Solution", salt.density,
                                 hasSalt ? 1 + saltComponents : 1, kStateLiquid);
  solution->AddMaterial(water, 1 - saltFraction);
  const double cdFraction = salt.cadmiumMassFraction;
  const double clFraction = salt.chlorineMassFraction;
  if (!hasSalt) {
    // Pure water: the target has no cadmium or chlorine component.
  } else if (useIsotopes) {
    // Geant4 11.4.3 HP capture takes the element-wide cross section from its data set.
    // One isotope per component weights the sampled target by its own cross section.
    AddIsotopeComponents(*solution, *cd, cdFraction, salt.cadmiumAbundances);
    AddIsotopeComponents(*solution, *cl, clFraction, NaturalAbundances(*cl));
  } else {
    solution->AddElement(cd, cdFraction);
    solution->AddElement(cl, clFraction);
  }

  const double worldHalf = fOptions.worldHalf;
  auto world = new G4LogicalVolume(new G4Box("World", worldHalf, worldHalf, worldHalf),
      nist->FindOrBuildMaterial("G4_AIR"), "World");
  auto outer = new G4PVPlacement(nullptr, {}, world, "World", nullptr, false, 0);
  auto target = new G4LogicalVolume(new G4Box("Target", TargetHalfX, FaceHalf, FaceHalf),
      solution, "Target");
  auto tank = new G4LogicalVolume(new G4Box("Tank", TankHalfX, FaceHalf, FaceHalf),
      nist->FindOrBuildMaterial("G4_XYLENE"), "Tank");
  auto place = [&](G4LogicalVolume* volume, const char* name, G4ThreeVector position, int copy) {
    auto pv = new G4PVPlacement(nullptr, position, volume, name, world, false, copy);
    if (pv->CheckOverlaps(1000, 0, true)) {
      throw std::runtime_error("Detector volume overlap: " + G4String(name));
    }
    return pv;
  };
  if (fOptions.layout == Layout::TwoTriads) {
    // From the top (most negative x): S1, A, S2, B, S3. S2 is shared by both triads.
    constexpr double pitch = TankHalfX + TargetHalfX;
    place(tank, "S1", {-2 * pitch, 0, 0}, 0);
    place(target, "A", {-(TankHalfX + TargetHalfX), 0, 0}, 0);
    place(tank, "S2", {}, 1);
    place(target, "B", {TankHalfX + TargetHalfX, 0, 0}, 1);
    place(tank, "S3", {2 * pitch, 0, 0}, 2);
    return outer;
  }
  // Keep this placement order: E05, E06 and E10 depend on it.
  place(target, "Target", {}, 0);
  place(tank, "T0:L", {-(TargetHalfX + TankHalfX), 0, 0}, 0);
  place(tank, "T0:R", {TargetHalfX + TankHalfX, 0, 0}, 1);
  if (fOptions.shieldThickness > 0) {
    const double half = fOptions.shieldThickness / 2;
    auto material = nist->BuildMaterialWithNewDensity("ShieldWater", "G4_WATER",
                                                       ShieldDensity * g/cm3);
    auto shield = new G4LogicalVolume(new G4Box("Shield", SingleTriadHalfX, half, FaceHalf),
        material, "Shield");
    place(shield, "Shield", {0, -(FaceHalf + half), 0}, 0);
  }
  return outer;
}
