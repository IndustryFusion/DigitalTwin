# Licenses of parts inside packages of this image

`THIRD-PARTY-LICENSES.md` lists the packages of this repository. This file names what some of
the packages in this image carry inside them, and which license we take where a part offers two.
The sources of every part under a copyleft license are in this image's source image, named in
`README.md`.

## Parts bundled inside packages

| Part | Version | Inside | License | Text |
|---|---|---|---|---|
| libgfortran | 8.3.1 | numpy 1.24.4 (`numpy.libs/`) | GPL-3.0-or-later WITH GCC-exception-3.1 | in numpy's `LICENSE.txt` |
| libquadmath | 8.3.1 | numpy 1.24.4 (`numpy.libs/`) | LGPL-2.0-or-later | `libquadmath-COPYING.LIB` here (numpy's `LICENSE.txt` names no license for it) |
| OpenBLAS | 0.3.21 | numpy 1.24.4 (`numpy.libs/`) | BSD-3-Clause | in numpy's `LICENSE.txt` |
| Mozilla's CA certificates | as of the package | grpcio (`roots.pem`), pip (`pip/_vendor/certifi/cacert.pem`) | MPL-2.0 | https://mozilla.org/MPL/2.0/, also in grpcio's `LICENSE` |
| validate-pyproject | as of the package | setuptools (`setuptools/config/_validate_pyproject`) | MPL-2.0 | https://mozilla.org/MPL/2.0/, named in `setuptools/config/NOTICE` |
| autocommand | 2.2.2 | setuptools (`setuptools/_vendor/autocommand`) | LGPL-3.0-or-later | in its `dist-info` directory there |
| Public Suffix List | as of pymongo 4.20.3 | pymongo 4.20.3 (`pymongo/public_suffix_list.dat`) | MPL-2.0 | https://mozilla.org/MPL/2.0/ (the file ships in its source form; its header, which names the license, is removed in pymongo) |
| javax.activation-api | 1.2.0 | Apache Flink 1.20.4 (`flink-dist`) | CDDL-1.1 (chosen, see below) | in the jar |
| jaxb-api | 2.3.1 | Apache Flink 1.20.4 (`flink-dist`) | CDDL-1.1 (chosen, see below) | in the jar |

## Dual licenses: the side we take

| Part | Inside | Offered | We take | Text |
|---|---|---|---|---|
| javax.activation-api 1.2.0, jaxb-api 2.3.1 | Apache Flink 1.20.4 (`flink-dist`) | CDDL-1.1 or GPL-2.0 with the Classpath Exception | CDDL-1.1 | in the jar |
| JTS (jts-core) 1.19.0 | Apache Flink 1.20.4 (`flink-table-planner`) | EPL-2.0 or EDL-1.0 | EDL-1.0 (BSD style) | `jts-core-LICENSE_EDLv1.txt` here |
| zstd 1.6.0 | zstandard 0.26.0 (Python) | BSD-3-Clause or GPL-2.0-only | BSD-3-Clause | `zstd-LICENSE` here |
