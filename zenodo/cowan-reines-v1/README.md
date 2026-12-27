# Simulations of the Cowan–Reines neutrino experiment: delayed coincidence, detector response and backgrounds

Dataset version 1.0.0.

## What this is

In 1956, Cowan, Reines and their colleagues detected reactor antineutrinos through inverse beta decay: a positron gives a prompt signal, and the capture of the neutron on cadmium gives a delayed one a few microseconds later.
This dataset holds the raw output and the summaries of simulations that follow this method and the signals that can imitate it.

- **Python (idealized):** synthetic signals and backgrounds, and the delayed-coincidence selection.
- **Geant4 (simplified detector):** transport of positrons, neutrons, inverse beta decay events and cosmic-ray muons through slabs of cadmium chloride solution and xylene.

The simulations were made for a talk at a physics meetup in VRChat.
They come with their conditions, the predictions written down before the runs, and the predictions that failed.

## What this is not

- **Not a reproduction of the 1956 apparatus.** The geometry, the sources and the background rates are simplified or chosen for illustration. The fractions and rates here are not the efficiencies or the background rates of the experiment.
- **Not measured data.** Everything here is simulated.
- The detector response has no light transport, no photomultipliers, no quenching and no measurement error.

## The experiments

| ID | Tool | Question | Runs |
| --- | --- | --- | --- |
| E01–E04 | Python | Does the selection behave as the theory says, and what does a wider time window cost? | 3 seeds each |
| E05 | Geant4 | How often does a 2 MeV positron make a prompt candidate? | 3 × 10,000 positrons |
| E06 | Geant4 | Where and when are 10 keV neutrons captured? | 3 × 10,000 neutrons |
| E07 | Geant4 + Python | What does the amount of cadmium change for whole inverse beta decay events? | 10 runs at each of 3 levels, 100,117 events per level; reactor ON and OFF time series |
| E07 Cd-113 | Geant4 | Is it the density of Cd-113, or the rest of the target material? | 10 runs at each of 2 more combinations |
| E09 | Python | What is left of correlated backgrounds after subtracting reactor OFF from ON? | 12 runs of 100 s |
| E10 | Geant4 | How do the number and the time of the delayed signals depend on the amount of cadmium? | 3 × 10,000 neutrons at each of 4 levels |
| E11 | Geant4 | Can neutrons from outside imitate the delayed signal, and does a shield stop them? | 3 × 10,000 neutrons at each of 4 levels |
| E12 | Geant4 | Which cosmic-ray muons survive the energy cuts and the veto of a third tank? | 3 × 10,000 muons |

E08 (optical response) was planned and not done.

### Common conditions

| Item | Value |
| --- | --- |
| Detector (E05, E06, E07, E10) | Three slabs in contact: xylene 580 mm, target 76 mm, xylene 580 mm; faces 1,000 mm × 1,000 mm; surrounded by air |
| Detector (E11) | The same three slabs, with a slab of water of density 0.5 g/cm³ beside them (0, 500 or 1,016 mm thick) |
| Detector (E12) | Five slabs: xylene 580 mm, target 76 mm, xylene 580 mm, target 76 mm, xylene 580 mm |
| Target | Water with CdCl₂; the density of the solution is an assumption, 0.995 g/cm³ of water plus the salt (1.00 g/cm³ in E05 and E06, 1.1975 g/cm³ at Cd/H = 0.010) |
| Sources | E05: 2.0 MeV positrons; E06, E10: 10 keV neutrons; both uniform in the target and isotropic. E07: inverse beta decay kinematics with a U-235 antineutrino spectrum (Huber 2011, Eq. 22). E11: parallel beam of 2 MeV neutrons. E12: 4 GeV muons through the top face |
| Physics list | `G4EmStandardPhysics` (E05), `FTFP_BERT_HP` (all others); production cut 0.1 mm |
| Prompt candidate | Both tanks in the same time bin, 0.15–0.50 MeV in each |
| Delayed candidate | Both tanks above zero, sum 3–11 MeV |
| Time bin | 0.125 µs (Geant4 runs); the Python runs E01–E04 and E09 keep exact times |
| Software | Geant4 11.4.3 with G4NDL 4.7.1, GCC 13.3.0, in Docker (Ubuntu 24.04, Linux arm64), single thread; Python 3.12.16 and NumPy 2.5.5 on macOS arm64 |

The target of E05 and E06 has 0.5 % of CdCl₂ by mass (Cd/H ≈ 0.00025), much less than the Cd/H = 0.010 of the 1960 report.
E07, E10, E11 and E12 use Cd/H = 0.010 or vary it.

**Cadmium isotopes.** In Geant4 11.4.3 the high-precision neutron capture chooses the isotope of an element by abundance alone (Geant4 Bugzilla 2782).
The target therefore registers each isotope of Cd and Cl as a component of its own.
`e06-natural-check` holds the runs without this workaround: 282 of 2,234 thermal captures on Cd (12.6 %) were on Cd-113, against 2,151 of 2,153 (99.9 %) with it.

## Files

| File | Content |
| --- | --- |
| `results.tar.gz` | Summaries of every experiment (JSON, CSV): the numbers quoted below come from here |
| `formal-v1.tar.gz` | E01–E04, 12 runs |
| `e05-v1.tar.gz` | E05, 3 runs, native tables and the converted observations |
| `e06-v1.tar.gz` | E06, 3 runs |
| `e06-natural-check.tar.gz` | E06 without the isotope workaround, 2 runs, and 1 reference run with it |
| `e07-v1.tar.gz` | E07: 30 transport runs, 30 ON and 10 OFF time series, the primary particles, pilots and checks |
| `e07-cd113-v1.tar.gz` | E07 with the Cd-113 abundance doubled or halved: 20 runs, pilots and checks |
| `e09-v1.tar.gz` | E09, 12 runs |
| `e10-v1.tar.gz` | E10, 12 runs |
| `e11-v1.tar.gz` | E11, 12 runs |
| `e12-v1.tar.gz` | E12, 3 runs |
| `PROVENANCE.json` | Revision of the repository, digests and sizes of the archives, software and image ids |
| `SHA256SUMS` | sha256 of every file above and of this README |

Each archive unpacks to a directory of its own name, with a `SHA256SUMS` of its content.
A run is a directory named `<batch>-<condition>-s<seed>`.

### Conditions in the run names

| Archive | Name | Condition |
| --- | --- | --- |
| `e07-v1` | `cd0`, `cd005`, `cd010` | Cd/H = 0, 0.005, 0.010 |
| | `primaries` | Input of the transport: positron and neutron of each event, with the truth of the generator |
| | `on-cd0`, `on-cd005`, `on-cd010`, `off` | Time series of 100 s with the reactor ON (transport results plus backgrounds) or OFF (backgrounds only) |
| | `pilot-*`, `check-*` | Pilots and checks, not part of the results |
| `e07-cd113-v1` | `m010c005` | Material of Cd/H = 0.010 with the Cd-113 density of 0.005 |
| | `m005c010` | Material of Cd/H = 0.005 with the Cd-113 density of 0.010 |
| | `natural-*`, `pilot-*` | Checks and pilots, not part of the results |
| `e09-v1` | `cos25`, `cos100` | Correlated background of 25 or 100 Hz that does not depend on the reactor |
| | `cos100-rx25` | The same 100 Hz, and 25 Hz that follows the reactor |
| | `off-cos100` | Reactor OFF: no signal, 100 Hz of correlated background |
| `e10-v1` | `s110NN`, `s111NN`, `s112NN`, `s113NN` | Cd/H = 0, 0.00025, 0.0025, 0.010 |
| `e11-v1` | `t0`, `t500`, `t1016` | Shield of 0, 500 or 1,016 mm |
| | `nocd` | No shield and no cadmium |

### Tables

The tables are CSV with a header line, in UTF-8.
The names of the columns carry the units: `_us` microseconds, `_mev` MeV, `_mm` millimetres.
`T0:L` and `T0:R` are the two xylene tanks; in E12 the three tanks I, II and III are `S1`, `S2` and `S3`.

| Table | Where | Content |
| --- | --- | --- |
| `hits.csv` | Python runs, E05, E07 ON/OFF | Observed hits: time, tank, energy. This is all that the selection sees |
| `candidates.csv`, `candidates-main.csv`, `candidates-historical.csv` | same | Left and right hits in coincidence, classified as prompt, delayed or rejected. `main` uses the cuts above; `historical` the gates of the 1960 report (prompt 0.2–0.6 MeV; delayed at least 0.2 MeV in each tank) |
| `selections/w<W>/pairs.csv`, `pairs-main.csv`, `pairs-historical.csv` | same | Accepted pairs for a window of W µs (30 µs in E07) |
| `events.csv`, `hit_truth.csv`, `correlated.csv` | same | Truth of the generator, used for the evaluation only |
| `observations.csv` | Python runs, E05 | Observation intervals |
| `events.csv` | E06, E10 | How each primary neutron ended: outcome, volume, process, time, captured nucleus |
| `fates.csv`, `captures.csv`, `entries.csv` | E07, E11, E12 | How each primary ended, every neutron capture, and the first entry of the primary into each volume (`entries.csv`: E11, E12) |
| `detector_deposits.csv`, `deposits.csv`, `geant4_deposits.csv` | Geant4 runs | Energy deposits in the tanks. One row per step, except in E11 and E12: one row per event, tank and time bin |
| `capture_photons.csv`, `capture_deposit_ids.csv` | E06, E07, E10 | Gamma rays of the captures, and the deposits that descend from them |
| `annihilation_photons.csv`, `flight_checks.csv`, `diagnostics.csv` | E05, E07 | Annihilation photons and checks of energy and momentum |
| `primaries.csv` | E07, E11, E12 | Primary particles |

Next to the tables of a Geant4 run are its conditions (`conditions.json` or `run.json`), its log (`transport.log`), the command and the image id (`execution.json`), and in `build/` the source of the program (`transport-source.tar.gz`), the CMake cache, the versions of the compiler and of the Geant4 data libraries.
For E05 they are in `source/native/`, next to a copy of the analysis code in `source/code/`.

## Results

The intervals and errors are statistical, for the conditions of the model.
The documents in the repository (in Japanese) give the full tables, the predictions and the checks.

| Experiment | Result | Summary |
| --- | --- | --- |
| E01 | Mean delay of 300,000 signals 4.0075 µs for a time constant of 4 µs | `formal-v1/aggregate.json` |
| E02, E03 | Accidental pairs and accepted signals agree with the theory in all six windows, by the criteria fixed before the runs | same |
| E04 | Widening the window from 1 to 16 µs raises the accepted signals from 22.5 % to 95.0 % and lowers the purity from 84.0 % to 59.5 %. At 32 µs the accepted signals fall to 94.0 %, because pairs compete for the same hits | same |
| E05 | 4,935 of 30,000 positrons make a prompt candidate: 16.45 % (95 % interval 16.03–16.87 %) | `e05-v1/aggregate.json` |
| E06 | 26,285 of 30,000 neutrons are captured, 13,528 of them on Cd | `e06-v1/aggregate.json` |
| E07 | Raising Cd/H from 0.005 to 0.010 shortens the mean time difference of the pairs (0.75–7 µs) from 3.02 to 2.68 µs. The number of pairs hardly changes: ratio 1.014 ± 0.023 | `e07-v1/aggregate.json` |
| E07 Cd-113 | The two effects cancel: doubling Cd-113 alone multiplies the pairs by 1.14, changing the rest of the material alone by 0.89 | `e07-cd113-v1/aggregate.json` |
| E09 | Correlated background that does not depend on the reactor cancels in ON − OFF; the part that follows the reactor stays | `e09-v1/aggregate.json` |
| E10 | Delayed signals: 14 of 30,000 neutrons without Cd (0.05 %), 10,242 at Cd/H = 0.010 (34.1 %), with a median time of 2.75 µs | `e10-v1/aggregate.json` |
| E11 | 895 of 30,000 neutrons from outside make a delayed candidate; 37 behind 500 mm of the shield, 0 behind 1,016 mm, 15 without Cd | `e11-v1/aggregate.json` |
| E12 | 14,968 of 30,000 muons fire tanks I and II together. The third tank vetoes 7,424 of them; the energy cuts leave 4, and the veto removes none of these 4 | `e12-v1/aggregate.json` |

### Predictions that failed

The predictions and the criteria were fixed before the runs and not changed afterwards.
These are the main ones that failed; the documents in the repository list all of them.

- **E07:** the number of pairs was expected to grow with Cd in the range 0.75–7 µs and to stay the same in 0–30 µs. It stayed the same in the first (1.014 ± 0.023) and fell in the second (0.930 ± 0.019). Three of eight criteria failed (`q2a`, `q2b`, `q2c`).
- **E09:** subtracting an estimate of the accidental pairs removes too much for windows of 16 and 32 µs. Criteria `b2` and `b3` failed there.
- **E10:** the fraction of delayed signals was expected to grow with every step of Cd. It does not grow from Cd/H = 0.0025 (34.87 %) to 0.010 (34.14 %); the 95 % intervals overlap.
- **E11:** 5–15 % was expected without a shield; the result is 2.98 %.
- **E12:** the 4 muons that survive were expected to come from neutron captures. All 4 entered tank I only and left it through the side, at the time of the muon; they seem to have grazed it.

## Known limitations

- The background rates of E02, E04, E07 and E09 are synthetic. E07 was tuned to the ratio of signal to accidental pairs of about 4 to 1 in the 1960 report.
- The faces of the detector are 1,000 mm × 1,000 mm, smaller than the 1,320 mm × 1,830 mm of the 1960 report, so more particles leave it.
- At Cd/H = 0.010 in E10, 76.7 % of the captures happen within 11 µs; the 1960 report gives more than 95 %. The sources, the geometry and the materials differ, and which of them matters was not studied.
- The densities of the concentrated solutions were not compared with measured ones.
- The direction of the antineutrinos in E07 (33° from the axis of the slabs) is an estimate.
- E11 has one energy and one direction, and its shield is water of low density, without the cellulose of the wet sawdust of 1956; E12 has one energy, and muons through the top face only.
- In E07 Cd-113, the fraction of events with a prompt candidate differs by 2.4 σ from what the material alone would give. The cause was not identified; a statistical fluctuation is not excluded.
- The three levels of E07 share the primary particles, so their counts are not independent.

## Notes on the files

- **The files are as the programs wrote them.** The records of commands (`execution.json`, `primaries.json`, `driver.log`, and one line of `results/e07-v1/aggregate.json`) contain paths of temporary working directories such as `/private/tmp/…`. They were left in place, because the published summaries hold the sha256 of some of these files.
- `git_dirty: true` in the provenance of `formal-v1` and `e09-v1` means that they ran before the code was committed. The sha256 of every source file is recorded in the summary; they match commits `269382d` (`formal-v1`) and `938f58a` (`e09-v1`).
- The times of the files in the archives are all set to the time of the last result.

## Not included

| Item | Where to get it |
| --- | --- |
| Geant4 and its data libraries | <https://geant4.web.cern.ch/>; `build/datasets.txt` lists the versions |
| The Docker images | Build them from `transport-source.tar.gz` or from the repository. The digest will differ from the image ids recorded here |
| Figures, slides and documents | The repository below |
| The new transport runs made while reviewing E07 Cd-113 | Not kept |

## How to check and to reproduce

Code: <https://github.com/s-sasaki-earthsea-wizard/vrc-cowan-reines-neutrino-LT>, tag `dataset-v1.0.0`.

Check the download:

```bash
sha256sum -c SHA256SUMS                       # shasum -a 256 -c on macOS
tar xzf e12-v1.tar.gz
(cd e12-v1 && sha256sum -c --quiet SHA256SUMS)
```

Put the raw data back where the scripts of the repository expect them, from the root of a clone:

```bash
mkdir -p data/raw
for a in e06-natural-check e07-v1 e07-cd113-v1 e09-v1 e11-v1 e12-v1; do
  tar xzf "$DOWNLOAD/$a.tar.gz" -C data/raw
done
for a in formal-v1 e05-v1 e06-v1 e10-v1; do   # one directory per run, without the name of the batch
  tar xzf "$DOWNLOAD/$a.tar.gz" -C data/raw --strip-components 1 --exclude "$a/SHA256SUMS"
done
```

Count the results again from the raw tables. These scripts need Python and SQLite only, and do not use the analysis code:

```bash
python3 scripts/verify_external_sqlite.py e12 data/results/e12-v1/aggregate.json /tmp/e12.json data/raw/e12-v1/e12-v1-s*
python3 scripts/verify_external_sqlite.py e11 data/results/e11-v1/aggregate.json /tmp/e11.json data/raw/e11-v1/e11-v1-*
python3 scripts/verify_e09_sqlite.py data/results/e09-v1/aggregate.json data/raw/e09-v1 /tmp/e09.json
python3 scripts/verify_e07_sqlite.py data/results/e07-v1/aggregate.json data/raw/e07-v1 /tmp/e07.json
python3 scripts/verify_e07_sqlite.py data/results/e07-cd113-v1/aggregate.json data/raw/e07-cd113-v1 /tmp/e07-cd113.json
```

The scripts stop with an error when a number differs. Their reports equal the files `sqlite_check.json` in `data/results/`, except for the version of SQLite.

`simulation/README.md` in the repository has the commands that run the simulations again.

## How to cite

Please cite this dataset by its DOI on the Zenodo record.
If you use the Geant4 runs, please also cite Geant4 as its authors ask:

- S. Agostinelli et al., "Geant4—a simulation toolkit", Nucl. Instrum. Meth. A 506 (2003) 250–303, [doi:10.1016/S0168-9002(03)01368-8](https://doi.org/10.1016/S0168-9002(03)01368-8)
- J. Allison et al., "Geant4 developments and applications", IEEE Trans. Nucl. Sci. 53 (2006) 270–278, [doi:10.1109/TNS.2006.869826](https://doi.org/10.1109/TNS.2006.869826)
- J. Allison et al., "Recent developments in Geant4", Nucl. Instrum. Meth. A 835 (2016) 186–225, [doi:10.1016/j.nima.2016.06.125](https://doi.org/10.1016/j.nima.2016.06.125)

References for the experiment and the model:

- C. L. Cowan, Jr., F. Reines, F. B. Harrison, H. W. Kruse, A. D. McGuire, "Detection of the Free Neutrino: a Confirmation", Science 124 (1956) 103–104, [doi:10.1126/science.124.3212.103](https://doi.org/10.1126/science.124.3212.103)
- F. Reines, C. L. Cowan, Jr., F. B. Harrison, A. D. McGuire, H. W. Kruse, "Detection of the Free Antineutrino", Phys. Rev. 117 (1960) 159–173, [doi:10.1103/PhysRev.117.159](https://doi.org/10.1103/PhysRev.117.159) (the "1960 report" above)
- P. Vogel, J. F. Beacom, "Angular distribution of neutron inverse beta decay", Phys. Rev. D 60 (1999) 053003, [doi:10.1103/PhysRevD.60.053003](https://doi.org/10.1103/PhysRevD.60.053003)
- P. Huber, "Determination of antineutrino spectra from nuclear reactors", Phys. Rev. C 84 (2011) 024617, [doi:10.1103/PhysRevC.84.024617](https://doi.org/10.1103/PhysRevC.84.024617)

## Licence and credits

| Part | Licence |
| --- | --- |
| The data, the summaries and the documents of this record | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Source code inside the archives: `build/transport-source.tar.gz`, and `source/code/` in `e05-v1` | Apache License 2.0, or any later version |
| `build/G4DatasetDefinitions.cmake`, copied unchanged from Geant4 11.4.3 | Geant4 Software License, reproduced below |

The same summaries are in the Git repository under the Apache License 2.0 or later; you may use them under either licence.

This product includes software developed by Members of the Geant4 Collaboration ( http://cern.ch/geant4 ).

The transport uses the data libraries distributed with Geant4, which are compiled from external sources, among them ENSDF and JEFF-3.3; see [the credits of the Geant4 collaboration](https://geant4.web.cern.ch/download/data_files_citations).

This description and the packaging were prepared with AI assistance.

### Geant4 Software License

It applies to the files `G4DatasetDefinitions.cmake`.

```text
Geant4 Software License
Version 1.0, 28 June 2006

Copyright (c) Copyright Holders of the Geant4 Collaboration, 1994-2006.
See http://cern.ch/geant4/license for details on the copyright holders.  All
rights not expressly granted under this license are reserved.

This software includes voluntary contributions made to Geant4.
See http://cern.ch/geant4 for more information on Geant4.

Installation, use, reproduction, display, modification and redistribution of
this software, with or without modification, in source and binary forms, are
permitted on a non-exclusive basis. Any exercise of rights by you under this
license is subject to the following conditions:

1. Redistributions of this software,  in whole or in part,  with  or without
   modification, must reproduce the above copyright notice and these license
   conditions  in  this  software,  the  user  documentation  and  any other
   materials provided with the redistributed software.

2. The user documentation,if any,included with a redistribution,must include
   the following notice:"This product includes software developed by Members
   of the Geant4 Collaboration ( http://cern.ch/geant4 )."
   If that  is  where  third-party  acknowledgments  normally  appear,  this
   acknowledgment  must  be  reproduced  in  the  modified  version  of this
   software itself.

3. The names "Geant4" and "The Geant4 toolkit" may not be used to endorse or
   promote software,or products derived therefrom, except with prior written
   permission  by  license@geant4.org.  If this software is redistributed in
   modified form,  the name  and  reference of  the modified version must be
   clearly distinguishable from that of this software.

4. You are under no obligation to provide anyone with  any  modifications of
   this software that you may develop,including but not limited to bug fixes,
   patches,  upgrades  or  other enhancements or derivatives of the features,
   functionality or performance of this software. However, if you publish or
   distribute your modifications without  contemporaneously  requiring users
   to enter into a separate written license agreement,  then  you are deemed
   to have granted all  Members  and all  Copyright Holders  of  the  Geant4
   Collaboration  a license to your  modifications,  including modifications
   protected by any patent owned by you,under the conditions of this license.

5. You may not include  this  software in  whole or in part in any patent or
   patent  application  in  respect  of  any  modification  of this software
   developed by you.


6. DISCLAIMER

 THIS SOFTWARE IS PROVIDED BY THE MEMBERS AND COPYRIGHT HOLDERS OF THE GEANT4
 COLLABORATION AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES,
 INCLUDING,  BUT NOT LIMITED TO,  IMPLIED WARRANTIES OF  MERCHANTABILITY,  OF
 SATISFACTORY QUALITY,  AND FITNESS  FOR  A  PARTICULAR PURPOSE  OR  USE  ARE
 DISCLAIMED. THE MEMBERS OF THE GEANT4 COLLABORATION AND CONTRIBUTORS MAKE NO
 REPRESENTATION THAT THE SOFTWARE AND MODIFICATIONS THEREOF,WILL NOT INFRINGE
 ANY PATENT, COPYRIGHT, TRADE SECRET OR OTHER PROPRIETARY RIGHT.

7. LIMITATION OF LIABILITY

 THE  MEMBERS  AND  COPYRIGHT   HOLDERS  OF  THE   GEANT4  COLLABORATION  AND
 CONTRIBUTORS SHALL HAVE NO LIABILITY FOR DIRECT,INDIRECT,SPECIAL, INCIDENTAL,
 CONSEQUENTIAL,  EXEMPLARY,  OR PUNITIVE DAMAGES  OF  ANY CHARACTER INCLUDING,
 WITHOUT LIMITATION, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES, LOSS OF USE,
 DATA OR PROFITS,  OR BUSINESS INTERRUPTION, HOWEVER CAUSED AND ON ANY THEORY
 OF CONTRACT,  WARRANTY, TORT  (INCLUDING NEGLIGENCE),  PRODUCT LIABILITY  OR
 OTHERWISE,  ARISING IN  ANY WAY  OUT OF THE USE  OF  THIS SOFTWARE,  EVEN IF
 ADVISED OF THE POSSIBILITY OF SUCH DAMAGES.

8. This license  shall terminate with immediate effect and without notice if
   you  fail  to  comply with any  of  the terms of this license,  or if you
   institute litigation against any Member or Copyright Holder of the Geant4
   Collaboration with regard to this software.
```
