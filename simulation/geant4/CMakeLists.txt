cmake_minimum_required(VERSION 3.20)
project(CowanReinesSim LANGUAGES CXX)
find_package(Geant4 11.4.3 EXACT REQUIRED)
include(GNUInstallDirs)
add_executable(cowan_reines_sim cowan_reines_sim.cc
  src/DetectorConstruction.cc src/PhysicsList.cc src/PrimaryGeneratorAction.cc
  src/RunAction.cc src/ResponseActions.cc)
target_include_directories(cowan_reines_sim PRIVATE include ${Geant4_INCLUDE_DIRS})
target_compile_features(cowan_reines_sim PRIVATE cxx_std_17)
target_compile_definitions(cowan_reines_sim PRIVATE
  E05_MACRO="${CMAKE_INSTALL_FULL_DATADIR}/e05/run.mac")
target_link_libraries(cowan_reines_sim PRIVATE ${Geant4_LIBRARIES})

add_executable(cowan_reines_neutron cowan_reines_neutron.cc src/DetectorConstruction.cc)
target_include_directories(cowan_reines_neutron PRIVATE include ${Geant4_INCLUDE_DIRS})
target_compile_features(cowan_reines_neutron PRIVATE cxx_std_17)
target_link_libraries(cowan_reines_neutron PRIVATE ${Geant4_LIBRARIES})

add_executable(cowan_reines_external cowan_reines_external.cc src/DetectorConstruction.cc)
target_include_directories(cowan_reines_external PRIVATE include ${Geant4_INCLUDE_DIRS})
target_compile_features(cowan_reines_external PRIVATE cxx_std_17)
target_link_libraries(cowan_reines_external PRIVATE ${Geant4_LIBRARIES})

add_executable(cowan_reines_ibd cowan_reines_ibd.cc src/DetectorConstruction.cc)
target_include_directories(cowan_reines_ibd PRIVATE include ${Geant4_INCLUDE_DIRS})
target_compile_features(cowan_reines_ibd PRIVATE cxx_std_17)
target_link_libraries(cowan_reines_ibd PRIVATE ${Geant4_LIBRARIES})

install(TARGETS cowan_reines_sim cowan_reines_neutron cowan_reines_external cowan_reines_ibd)
install(FILES macros/run.mac DESTINATION ${CMAKE_INSTALL_DATADIR}/e05)
