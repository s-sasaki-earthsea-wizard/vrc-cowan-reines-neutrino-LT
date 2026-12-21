#pragma once

#include "G4VUserDetectorConstruction.hh"
#include "G4SystemOfUnits.hh"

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
  };

  explicit DetectorConstruction(TargetComposition composition = TargetComposition::NaturalElements,
                                double saltMassFraction = DefaultSaltMassFraction);
  explicit DetectorConstruction(const Options& options);
  static double SolutionDensity(double saltMassFraction);
  static double CadmiumPerHydrogen(double saltMassFraction);
  G4VPhysicalVolume* Construct() override;

private:
  Options fOptions;
};
