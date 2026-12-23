# DockSeal Third-Party Notices

These notices document the exact external packages and narrow license exceptions used by the Stage 3 runtime. They do not widen the project's general license allowlist.

## SciPy 1.17.1

SciPy is distributed under BSD-3-Clause. The pinned SciPy 1.17.1 wheel metadata also records these bundled components:

- OpenBLAS: BSD-3-Clause.
- LAPACK: BSD-3-Clause-Open-MPI.
- GCC runtime library `libgfortran`: GPL-3.0-or-later WITH GCC-exception-3.1.
- `libquadmath`: LGPL-2.1-or-later.

Owner-authorized exception: allow only the exact SciPy 1.17.1 package whose installed license metadata fingerprint is `1b378d17851bc487bddae67bf9b2c26aff2ec64fa532dd54c1b7493af5585b8e`. A different version or changed metadata fails the audit. The exception is limited to this package and does not permit standalone GPL dependencies such as molscrub or OpenBabel.

Sources: [SciPy 1.17.1 on PyPI](https://pypi.org/project/scipy/1.17.1/), [SciPy LICENSE.txt](https://github.com/scipy/scipy/blob/main/LICENSE.txt). The bundled component names and license identifiers are taken from the installed SciPy 1.17.1 wheel metadata.

## Gemmi 0.7.5

Gemmi is licensed under MPL-2.0. It is required by the pinned Meeko runtime. DockSeal uses Gemmi only as the unmodified external `gemmi==0.7.5` package. No Gemmi source is copied into DockSeal or modified.

Owner-authorized exception: allow only the exact Gemmi 0.7.5 package whose installed license metadata fingerprint is `0eec76ef41999889cf69b6ad744f86f332f0c66dbe80d556c394fe23231f8caf`. A different version or changed metadata fails the audit.

Sources: [Gemmi 0.7.5 on PyPI](https://pypi.org/project/gemmi/0.7.5/), [Gemmi upstream LICENSE.txt](https://github.com/project-gemmi/gemmi/blob/master/LICENSE.txt).

## Meeko 0.7.1

Meeko remains an external LGPL-2.1 dependency. Its source is not vendored or modified. Its official installation guide lists SciPy and Gemmi among the runtime requirements; those are declared directly and are handled only by the exact package-specific exceptions above.

Sources: [Meeko installation guide](https://meeko.readthedocs.io/en/release-doc/installation.html), [Meeko on PyPI](https://pypi.org/project/meeko/0.7.1/).

## Global restrictions remain in force

The audit continues to reject GPL, AGPL, non-commercial, proprietary, and unknown-license dependencies by default. The SciPy and Gemmi exceptions are exact package, version, and metadata-fingerprint matches only. They do not create a license class or wildcard exception.
