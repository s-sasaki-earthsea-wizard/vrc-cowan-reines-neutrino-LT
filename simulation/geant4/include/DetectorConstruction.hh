#pragma once

#include "G4VUserDetectorConstruction.hh"
#include "G4SystemOfUnits.hh"

class DetectorConstruction final : public G4VUserDetectorConstruction {
public:
  enum class TargetComposition { NaturalElements, IsotopeComponents };
  explicit DetectorConstruction(TargetComposition composition = TargetComposition::NaturalElements,
                                double saltMassFraction = DefaultSaltMassFraction);

  static constexpr double TargetHalfX = 38 * mm;
  static constexpr double TankHalfX = 290 * mm;
  static constexpr double FaceHalf = 500 * mm;
  static constexpr double DefaultSaltMassFraction = 0.005;
  // Water keeps this partial density (g/cm3) at every concentration, so hydrogen stays
  // fixed. The ratio is taken before applying units: the default is then exactly 1.00.
  static constexpr double WaterPartialDensity = 0.995;
  static double SolutionDensity(double saltMassFraction);
  static double CadmiumPerHydrogen(double saltMassFraction);
  G4VPhysicalVolume* Construct() override;

private:
  TargetComposition fComposition;
  double fSaltMassFraction;
};
