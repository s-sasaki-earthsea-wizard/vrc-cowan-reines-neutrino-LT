#pragma once

#include "G4VUserDetectorConstruction.hh"
#include "G4SystemOfUnits.hh"

#include <vector>

class DetectorConstruction final : public G4VUserDetectorConstruction {
public:
  enum class TargetComposition { NaturalElements, IsotopeComponents };
  // SingleTriad is the E05/E06/E10 detector (tank, target, tank along x). TwoTriads is the
  // 1956 five-layer stack S1, A, S2, B, S3 (E12), in which S2 belongs to both triads.
  enum class Layout { SingleTriad, TwoTriads };

  static constexpr double TargetHalfX = 38 * mm;
  static constexpr double TankHalfX = 290 * mm;
  static constexpr double FaceHalf = 500 * mm;
  static constexpr double SingleTriadHalfX = TargetHalfX + 2 * TankHalfX;
  static constexpr double TwoTriadHalfX = 2 * TargetHalfX + 3 * TankHalfX;
  static constexpr double DefaultSaltMassFraction = 0.005;
  // The E05/E06/E10 world. Changing it would change their transport.
  static constexpr double DefaultWorldHalf = 1 * m;
  // E11 and E12 need room for a 1016 mm shield and a source outside it.
  static constexpr double ExtendedWorldHalf = 2.5 * m;
  // Wet sawdust of the 1956 absorption test, modelled as water at this density (g/cm3).
  static constexpr double ShieldDensity = 0.5;
  // Water keeps this partial density (g/cm3) at every concentration, so hydrogen stays
  // fixed. The ratio is taken before applying units: the default is then exactly 1.00.
  static constexpr double WaterPartialDensity = 0.995;

  struct Options {
    TargetComposition composition;
    double saltMassFraction;
    Layout layout;
    // Thickness of a shield slab on the -y face of a single triad; zero means none.
    double shieldThickness;
    double worldHalf;
    // E07 Cd-113 substitution: the Cd-113 abundance is multiplied by this factor and the
    // difference is taken from or given to Cd-112. One keeps the natural element.
    double cd113Scale = 1;
  };

  // The CdCl2 of the target. For a Cd-113 scale other than one, the H, O, Cd and Cl atom
  // number densities stay those of the natural salt at the given mass fraction.
  struct SaltComposition {
    double saltMassFraction;
    double cadmiumMassFraction;
    double chlorineMassFraction;
    double density;
    // Relative abundances, in the order of the NIST Cd isotope vector.
    std::vector<double> cadmiumAbundances;
  };

  explicit DetectorConstruction(TargetComposition composition = TargetComposition::NaturalElements,
                                double saltMassFraction = DefaultSaltMassFraction);
  explicit DetectorConstruction(const Options& options);
  static double SolutionDensity(double saltMassFraction);
  static double CadmiumPerHydrogen(double saltMassFraction);
  static SaltComposition Salt(double naturalSaltMassFraction, double cd113Scale);
  G4VPhysicalVolume* Construct() override;

private:
  Options fOptions;
};
