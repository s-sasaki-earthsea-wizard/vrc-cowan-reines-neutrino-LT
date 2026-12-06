#pragma once

#include "G4VUserDetectorConstruction.hh"
#include "G4SystemOfUnits.hh"

class DetectorConstruction final : public G4VUserDetectorConstruction {
public:
  static constexpr double TargetHalfX = 38 * mm;
  static constexpr double TankHalfX = 290 * mm;
  static constexpr double FaceHalf = 500 * mm;
  G4VPhysicalVolume* Construct() override;
};
