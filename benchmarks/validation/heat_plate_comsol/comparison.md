<!-- Written by compare.py; do not edit by hand. -->

| run | degree | cells | unknowns | time_steps | elapsed_s |
| --- | --- | --- | --- | --- | --- |
| heat_plate_comsol | P2 | 4158 | 15302 | 300 | 6.5 |
| p1_h1 | P1 | 231905 | 89746 | 300 | 54.3 |
| p1_h2 | P1 | 30740 | 13846 | 300 | 6.9 |
| p1_h4 | P1 | 4158 | 2476 | 300 | 2.7 |
| p2_h2 | P2 | 30740 | 96874 | 300 | 35.2 |
| p2_h4_dt05 | P2 | 4158 | 15302 | 600 | 8.6 |

| run | study | quantity | unit | time_s | omphys | comsol | difference | relative_error | comsol_spread |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| heat_plate_comsol | steady | T max | K |  | 360.684927 | 360.691379 | -0.00645 | -1.79e-05 | -0.0087 |
| heat_plate_comsol | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| heat_plate_comsol | steady | heat flow cold | W |  | 15.5810041 | 15.5809248 | 7.93e-05 | 5.09e-06 | 9.2e-05 |
| heat_plate_comsol | steady | heat flow top | W |  | 4.41899588 | 4.41907517 | -7.93e-05 | -1.79e-05 | -9.2e-05 |
| heat_plate_comsol | warm_up | heat flow cold | W | 299.5 | 8.86713453 | 8.86756658 | -0.000432 | -4.87e-05 | 0.00026 |
| heat_plate_comsol | warm_up | heat flow top | W | 299.5 | 2.90564999 | 2.90585349 | -0.000203 | -7.00e-05 | -4.6e-05 |
| heat_plate_comsol | steady | heat flow cold + top | W |  | 20 | 20 | -1.2e-11 | -6.02e-13 |  |
| p1_h1 | steady | T max | K |  | 360.675846 | 360.691379 | -0.0155 | -4.31e-05 | -0.0087 |
| p1_h1 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p1_h1 | steady | heat flow cold | W |  | 15.5810616 | 15.5809248 | 0.000137 | 8.78e-06 | 9.2e-05 |
| p1_h1 | steady | heat flow top | W |  | 4.41893837 | 4.41907517 | -0.000137 | -3.10e-05 | -9.2e-05 |
| p1_h1 | warm_up | heat flow cold | W | 299.5 | 8.86734146 | 8.86756658 | -0.000225 | -2.54e-05 | 0.00026 |
| p1_h1 | warm_up | heat flow top | W | 299.5 | 2.90567004 | 2.90585349 | -0.000183 | -6.31e-05 | -4.6e-05 |
| p1_h1 | steady | heat flow cold + top | W |  | 20 | 20 | -5.27e-11 | -2.64e-12 |  |
| p1_h2 | steady | T max | K |  | 360.631158 | 360.691379 | -0.0602 | -1.67e-04 | -0.0087 |
| p1_h2 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p1_h2 | steady | heat flow cold | W |  | 15.5814116 | 15.5809248 | 0.000487 | 3.12e-05 | 9.2e-05 |
| p1_h2 | steady | heat flow top | W |  | 4.41858839 | 4.41907517 | -0.000487 | -1.10e-04 | -9.2e-05 |
| p1_h2 | warm_up | heat flow cold | W | 299.5 | 8.86848853 | 8.86756658 | 0.000922 | 1.04e-04 | 0.00026 |
| p1_h2 | warm_up | heat flow top | W | 299.5 | 2.90563177 | 2.90585349 | -0.000222 | -7.63e-05 | -4.6e-05 |
| p1_h2 | steady | heat flow cold + top | W |  | 20 | 20 | 1.47e-11 | 7.37e-13 |  |
| p1_h4 | steady | T max | K |  | 360.562933 | 360.691379 | -0.128 | -3.56e-04 | -0.0087 |
| p1_h4 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p1_h4 | steady | heat flow cold | W |  | 15.5818047 | 15.5809248 | 0.00088 | 5.65e-05 | 9.2e-05 |
| p1_h4 | steady | heat flow top | W |  | 4.4181953 | 4.41907517 | -0.00088 | -1.99e-04 | -9.2e-05 |
| p1_h4 | warm_up | heat flow cold | W | 299.5 | 8.87025289 | 8.86756658 | 0.00269 | 3.03e-04 | 0.00026 |
| p1_h4 | warm_up | heat flow top | W | 299.5 | 2.90578711 | 2.90585349 | -6.64e-05 | -2.28e-05 | -4.6e-05 |
| p1_h4 | steady | heat flow cold + top | W |  | 20 | 20 | -1.71e-13 | -8.53e-15 |  |
| p2_h2 | steady | T max | K |  | 360.694444 | 360.691379 | 0.00306 | 8.50e-06 | -0.0087 |
| p2_h2 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p2_h2 | steady | heat flow cold | W |  | 15.5808977 | 15.5809248 | -2.71e-05 | -1.74e-06 | 9.2e-05 |
| p2_h2 | steady | heat flow top | W |  | 4.41910228 | 4.41907517 | 2.71e-05 | 6.13e-06 | -9.2e-05 |
| p2_h2 | warm_up | heat flow cold | W | 299.5 | 8.86684009 | 8.86756658 | -0.000726 | -8.19e-05 | 0.00026 |
| p2_h2 | warm_up | heat flow top | W | 299.5 | 2.90570547 | 2.90585349 | -0.000148 | -5.09e-05 | -4.6e-05 |
| p2_h2 | steady | heat flow cold + top | W |  | 20 | 20 | 2.36e-11 | 1.18e-12 |  |
| p2_h4_dt05 | steady | T max | K |  | 360.684927 | 360.691379 | -0.00645 | -1.79e-05 | -0.0087 |
| p2_h4_dt05 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p2_h4_dt05 | steady | heat flow cold | W |  | 15.5810041 | 15.5809248 | 7.93e-05 | 5.09e-06 | 9.2e-05 |
| p2_h4_dt05 | steady | heat flow top | W |  | 4.41899588 | 4.41907517 | -7.93e-05 | -1.79e-05 | -9.2e-05 |
| p2_h4_dt05 | warm_up | heat flow cold | W | 299.75 | 8.873325 | 8.87369955 | -0.000375 | -4.22e-05 | 0.00026 |
| p2_h4_dt05 | warm_up | heat flow top | W | 299.75 | 2.90704691 | 2.9072366 | -0.00019 | -6.52e-05 | -4.6e-05 |
| p2_h4_dt05 | steady | heat flow cold + top | W |  | 20 | 20 | -1.2e-11 | -6.02e-13 |  |
