<!-- Written by compare.py; do not edit by hand. -->

| run | degree | cells | unknowns | time_steps | elapsed_s |
| --- | --- | --- | --- | --- | --- |
| heat_plate_reference | P2 | 4158 | 15302 | 300 | 9.8 |
| p1_h1 | P1 | 231905 | 89746 | 300 | 48.3 |
| p1_h2 | P1 | 30740 | 13846 | 300 | 7.7 |
| p1_h4 | P1 | 4158 | 2476 | 300 | 3.1 |
| p2_h2 | P2 | 30740 | 96874 | 300 | 33.1 |
| p2_h4_dt05 | P2 | 4158 | 15302 | 600 | 6.8 |

Stationary cut line (y = 10 mm, z = 5 mm), Omphys - reference (finest mesh) at the reference's x positions:

| run | points | max_abs_difference_K | x_at_max_m | rms_difference_K | reference_spread_max_abs_K | reference_spread_rms_K |
| --- | --- | --- | --- | --- | --- | --- |
| heat_plate_reference | 101 | 0.00694 | 0.016 | 0.00313 | 0.00922 | 0.00422 |
| p1_h1 | 101 | 0.0175 | 0.014 | 0.00806 | 0.00922 | 0.00422 |
| p1_h2 | 101 | 0.0702 | 0.013 | 0.0317 | 0.00922 | 0.00422 |
| p1_h4 | 101 | 0.163 | 0.018 | 0.0714 | 0.00922 | 0.00422 |
| p2_h2 | 101 | 0.00326 | 0.021 | 0.00153 | 0.00922 | 0.00422 |
| p2_h4_dt05 | 101 | 0.00694 | 0.016 | 0.00313 | 0.00922 | 0.00422 |

| run | study | quantity | unit | time_s | omphys | difference | relative_error | reference_spread |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| heat_plate_reference | steady | T max | K |  | 360.684927 | -0.00645 | -1.79e-05 | -0.0087 |
| heat_plate_reference | steady | T min | K |  | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| heat_plate_reference | steady | heat flow cold | W |  | 15.5810041 | 7.93e-05 | 5.09e-06 | 9.2e-05 |
| heat_plate_reference | steady | heat flow top | W |  | 4.41899588 | -7.93e-05 | -1.79e-05 | -9.2e-05 |
| heat_plate_reference | warm_up | heat flow cold | W | 299.5 | 8.86713453 | -0.000432 | -4.87e-05 | 0.00026 |
| heat_plate_reference | warm_up | heat flow top | W | 299.5 | 2.90564999 | -0.000203 | -7.00e-05 | -4.6e-05 |
| heat_plate_reference | steady | heat flow cold + top | W |  | 20 | -1.2e-11 | -6.02e-13 |  |
| heat_plate_reference | steady | T copper_centre | K |  | 360.047876 | -0.00633 | -1.76e-05 | -0.0085 |
| heat_plate_reference | steady | T plate_middle | K |  | 321.589733 | -0.000347 | -1.08e-06 | 0.00021 |
| heat_plate_reference | steady | T near_cold_face | K |  | 300.160896 | 3.58e-06 | 1.19e-08 | 5.5e-05 |
| heat_plate_reference | steady | T top_far | K |  | 327.956845 | 0.000479 | 1.46e-06 | 0.00051 |
| heat_plate_reference | warm_up | T copper_centre | K | 30 | 307.986597 | -0.00675 | -2.19e-05 | -0.0041 |
| heat_plate_reference | warm_up | T plate_middle | K | 30 | 293.622085 | 0.000657 | 2.24e-06 | 0.00018 |
| heat_plate_reference | warm_up | T near_cold_face | K | 30 | 293.166674 | 0.000108 | 3.67e-07 | 1.6e-05 |
| heat_plate_reference | warm_up | T top_far | K | 30 | 293.807571 | 0.00169 | 5.74e-06 | 0.00043 |
| heat_plate_reference | warm_up | T copper_centre | K | 60 | 314.809883 | -0.00613 | -1.95e-05 | -0.0054 |
| heat_plate_reference | warm_up | T plate_middle | K | 60 | 295.410984 | 0.000564 | 1.91e-06 | 0.00052 |
| heat_plate_reference | warm_up | T near_cold_face | K | 60 | 293.409008 | 0.000235 | 8.01e-07 | 0.00011 |
| heat_plate_reference | warm_up | T top_far | K | 60 | 296.216629 | 0.00159 | 5.36e-06 | 0.00093 |
| heat_plate_reference | warm_up | T copper_centre | K | 90 | 319.979687 | -0.00618 | -1.93e-05 | -0.0059 |
| heat_plate_reference | warm_up | T plate_middle | K | 90 | 297.667688 | 0.000616 | 2.07e-06 | 0.00065 |
| heat_plate_reference | warm_up | T near_cold_face | K | 90 | 293.883731 | 0.000327 | 1.11e-06 | 0.00017 |
| heat_plate_reference | warm_up | T top_far | K | 90 | 299.118142 | 0.00145 | 4.84e-06 | 0.0011 |
| heat_plate_reference | warm_up | T copper_centre | K | 120 | 324.33319 | -0.00636 | -1.96e-05 | -0.0066 |
| heat_plate_reference | warm_up | T plate_middle | K | 120 | 299.962108 | 0.000517 | 1.72e-06 | 0.00088 |
| heat_plate_reference | warm_up | T near_cold_face | K | 120 | 294.439131 | 0.000321 | 1.09e-06 | 0.0003 |
| heat_plate_reference | warm_up | T top_far | K | 120 | 301.968609 | 0.00119 | 3.95e-06 | 0.0012 |
| heat_plate_reference | warm_up | T copper_centre | K | 150 | 328.130231 | -0.00648 | -1.98e-05 | -0.0069 |
| heat_plate_reference | warm_up | T plate_middle | K | 150 | 302.132937 | 0.000192 | 6.36e-07 | 0.00079 |
| heat_plate_reference | warm_up | T near_cold_face | K | 150 | 294.99363 | 0.000202 | 6.83e-07 | 0.00028 |
| heat_plate_reference | warm_up | T top_far | K | 150 | 304.615681 | 0.000814 | 2.67e-06 | 0.0011 |
| heat_plate_reference | warm_up | T copper_centre | K | 180 | 331.489941 | -0.00674 | -2.03e-05 | -0.0072 |
| heat_plate_reference | warm_up | T plate_middle | K | 180 | 304.126497 | -0.000181 | -5.94e-07 | 0.00066 |
| heat_plate_reference | warm_up | T near_cold_face | K | 180 | 295.514671 | 7.2e-05 | 2.44e-07 | 0.00024 |
| heat_plate_reference | warm_up | T top_far | K | 180 | 307.024114 | 0.000422 | 1.38e-06 | 0.00098 |
| heat_plate_reference | warm_up | T copper_centre | K | 210 | 334.481994 | -0.00673 | -2.01e-05 | -0.0069 |
| heat_plate_reference | warm_up | T plate_middle | K | 210 | 305.932993 | -0.000494 | -1.62e-06 | 0.00064 |
| heat_plate_reference | warm_up | T near_cold_face | K | 210 | 295.991737 | -5.71e-05 | -1.93e-07 | 0.00019 |
| heat_plate_reference | warm_up | T top_far | K | 210 | 309.19678 | 0.00015 | 4.87e-07 | 0.001 |
| heat_plate_reference | warm_up | T copper_centre | K | 240 | 337.154661 | -0.00706 | -2.09e-05 | -0.0072 |
| heat_plate_reference | warm_up | T plate_middle | K | 240 | 307.559914 | -0.000808 | -2.63e-06 | 0.00056 |
| heat_plate_reference | warm_up | T near_cold_face | K | 240 | 296.423447 | -0.000155 | -5.22e-07 | 0.00017 |
| heat_plate_reference | warm_up | T top_far | K | 240 | 311.149279 | -0.000179 | -5.75e-07 | 0.00093 |
| heat_plate_reference | warm_up | T copper_centre | K | 270 | 339.545424 | -0.00723 | -2.13e-05 | -0.0073 |
| heat_plate_reference | warm_up | T plate_middle | K | 270 | 309.02088 | -0.001 | -3.25e-06 | 0.00055 |
| heat_plate_reference | warm_up | T near_cold_face | K | 270 | 296.811994 | -0.000217 | -7.32e-07 | 0.00016 |
| heat_plate_reference | warm_up | T top_far | K | 270 | 312.900822 | -0.000373 | -1.19e-06 | 0.00091 |
| heat_plate_reference | warm_up | T copper_centre | K | 300 | 341.685454 | -0.0074 | -2.16e-05 | -0.0074 |
| heat_plate_reference | warm_up | T plate_middle | K | 300 | 310.331028 | -0.00115 | -3.69e-06 | 0.00049 |
| heat_plate_reference | warm_up | T near_cold_face | K | 300 | 297.160802 | -0.000259 | -8.70e-07 | 0.00015 |
| heat_plate_reference | warm_up | T top_far | K | 300 | 314.47079 | -0.000522 | -1.66e-06 | 0.00084 |
| p1_h1 | steady | T max | K |  | 360.675846 | -0.0155 | -4.31e-05 | -0.0087 |
| p1_h1 | steady | T min | K |  | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p1_h1 | steady | heat flow cold | W |  | 15.5810616 | 0.000137 | 8.78e-06 | 9.2e-05 |
| p1_h1 | steady | heat flow top | W |  | 4.41893837 | -0.000137 | -3.10e-05 | -9.2e-05 |
| p1_h1 | warm_up | heat flow cold | W | 299.5 | 8.86734146 | -0.000225 | -2.54e-05 | 0.00026 |
| p1_h1 | warm_up | heat flow top | W | 299.5 | 2.90567004 | -0.000183 | -6.31e-05 | -4.6e-05 |
| p1_h1 | steady | heat flow cold + top | W |  | 20 | -5.27e-11 | -2.64e-12 |  |
| p1_h1 | steady | T copper_centre | K |  | 360.038138 | -0.0161 | -4.46e-05 | -0.0085 |
| p1_h1 | steady | T plate_middle | K |  | 321.590625 | 0.000545 | 1.70e-06 | 0.00021 |
| p1_h1 | steady | T near_cold_face | K |  | 300.160957 | 6.5e-05 | 2.17e-07 | 5.5e-05 |
| p1_h1 | steady | T top_far | K |  | 327.958216 | 0.00185 | 5.64e-06 | 0.00051 |
| p1_h1 | warm_up | T copper_centre | K | 30 | 307.980627 | -0.0127 | -4.13e-05 | -0.0041 |
| p1_h1 | warm_up | T plate_middle | K | 30 | 293.622599 | 0.00117 | 3.99e-06 | 0.00018 |
| p1_h1 | warm_up | T near_cold_face | K | 30 | 293.166618 | 5.15e-05 | 1.76e-07 | 1.6e-05 |
| p1_h1 | warm_up | T top_far | K | 30 | 293.80796 | 0.00207 | 7.06e-06 | 0.00043 |
| p1_h1 | warm_up | T copper_centre | K | 60 | 314.802485 | -0.0135 | -4.30e-05 | -0.0054 |
| p1_h1 | warm_up | T plate_middle | K | 60 | 295.412183 | 0.00176 | 5.97e-06 | 0.00052 |
| p1_h1 | warm_up | T near_cold_face | K | 60 | 293.408997 | 0.000224 | 7.64e-07 | 0.00011 |
| p1_h1 | warm_up | T top_far | K | 60 | 296.218162 | 0.00312 | 1.05e-05 | 0.00093 |
| p1_h1 | warm_up | T copper_centre | K | 90 | 319.97174 | -0.0141 | -4.42e-05 | -0.0059 |
| p1_h1 | warm_up | T plate_middle | K | 90 | 297.669245 | 0.00217 | 7.30e-06 | 0.00065 |
| p1_h1 | warm_up | T near_cold_face | K | 90 | 293.883854 | 0.00045 | 1.53e-06 | 0.00017 |
| p1_h1 | warm_up | T top_far | K | 90 | 299.120184 | 0.00349 | 1.17e-05 | 0.0011 |
| p1_h1 | warm_up | T copper_centre | K | 120 | 324.324977 | -0.0146 | -4.49e-05 | -0.0066 |
| p1_h1 | warm_up | T plate_middle | K | 120 | 299.963838 | 0.00225 | 7.49e-06 | 0.00088 |
| p1_h1 | warm_up | T near_cold_face | K | 120 | 294.439344 | 0.000533 | 1.81e-06 | 0.0003 |
| p1_h1 | warm_up | T top_far | K | 120 | 301.970845 | 0.00343 | 1.14e-05 | 0.0012 |
| p1_h1 | warm_up | T copper_centre | K | 150 | 328.121861 | -0.0149 | -4.53e-05 | -0.0069 |
| p1_h1 | warm_up | T plate_middle | K | 150 | 302.134729 | 0.00198 | 6.57e-06 | 0.00079 |
| p1_h1 | warm_up | T near_cold_face | K | 150 | 294.993886 | 0.000458 | 1.55e-06 | 0.00028 |
| p1_h1 | warm_up | T top_far | K | 150 | 304.617977 | 0.00311 | 1.02e-05 | 0.0011 |
| p1_h1 | warm_up | T copper_centre | K | 180 | 331.481464 | -0.0152 | -4.59e-05 | -0.0072 |
| p1_h1 | warm_up | T plate_middle | K | 180 | 304.128291 | 0.00161 | 5.31e-06 | 0.00066 |
| p1_h1 | warm_up | T near_cold_face | K | 180 | 295.514943 | 0.000344 | 1.16e-06 | 0.00024 |
| p1_h1 | warm_up | T top_far | K | 180 | 307.026411 | 0.00272 | 8.86e-06 | 0.00098 |
| p1_h1 | warm_up | T copper_centre | K | 210 | 334.473433 | -0.0153 | -4.57e-05 | -0.0069 |
| p1_h1 | warm_up | T plate_middle | K | 210 | 305.93476 | 0.00127 | 4.16e-06 | 0.00064 |
| p1_h1 | warm_up | T near_cold_face | K | 210 | 295.99201 | 0.000216 | 7.29e-07 | 0.00019 |
| p1_h1 | warm_up | T top_far | K | 210 | 309.199049 | 0.00242 | 7.83e-06 | 0.001 |
| p1_h1 | warm_up | T copper_centre | K | 240 | 337.146028 | -0.0157 | -4.65e-05 | -0.0072 |
| p1_h1 | warm_up | T plate_middle | K | 240 | 307.561639 | 0.000917 | 2.98e-06 | 0.00056 |
| p1_h1 | warm_up | T near_cold_face | K | 240 | 296.423714 | 0.000112 | 3.77e-07 | 0.00017 |
| p1_h1 | warm_up | T top_far | K | 240 | 311.151508 | 0.00205 | 6.59e-06 | 0.00093 |
| p1_h1 | warm_up | T copper_centre | K | 270 | 339.536725 | -0.0159 | -4.69e-05 | -0.0073 |
| p1_h1 | warm_up | T plate_middle | K | 270 | 309.022557 | 0.000674 | 2.18e-06 | 0.00055 |
| p1_h1 | warm_up | T near_cold_face | K | 270 | 296.812251 | 3.96e-05 | 1.33e-07 | 0.00016 |
| p1_h1 | warm_up | T top_far | K | 270 | 312.903006 | 0.00181 | 5.79e-06 | 0.00091 |
| p1_h1 | warm_up | T copper_centre | K | 300 | 341.676693 | -0.0162 | -4.73e-05 | -0.0074 |
| p1_h1 | warm_up | T plate_middle | K | 300 | 310.332656 | 0.000482 | 1.55e-06 | 0.00049 |
| p1_h1 | warm_up | T near_cold_face | K | 300 | 297.161048 | -1.3e-05 | -4.37e-08 | 0.00015 |
| p1_h1 | warm_up | T top_far | K | 300 | 314.472927 | 0.00162 | 5.14e-06 | 0.00084 |
| p1_h2 | steady | T max | K |  | 360.631158 | -0.0602 | -1.67e-04 | -0.0087 |
| p1_h2 | steady | T min | K |  | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p1_h2 | steady | heat flow cold | W |  | 15.5814116 | 0.000487 | 3.12e-05 | 9.2e-05 |
| p1_h2 | steady | heat flow top | W |  | 4.41858839 | -0.000487 | -1.10e-04 | -9.2e-05 |
| p1_h2 | warm_up | heat flow cold | W | 299.5 | 8.86848853 | 0.000922 | 1.04e-04 | 0.00026 |
| p1_h2 | warm_up | heat flow top | W | 299.5 | 2.90563177 | -0.000222 | -7.63e-05 | -4.6e-05 |
| p1_h2 | steady | heat flow cold + top | W |  | 20 | 1.47e-11 | 7.37e-13 |  |
| p1_h2 | steady | T copper_centre | K |  | 359.988823 | -0.0654 | -1.82e-04 | -0.0085 |
| p1_h2 | steady | T plate_middle | K |  | 321.593026 | 0.00295 | 9.16e-06 | 0.00021 |
| p1_h2 | steady | T near_cold_face | K |  | 300.161012 | 0.00012 | 3.99e-07 | 5.5e-05 |
| p1_h2 | steady | T top_far | K |  | 327.963813 | 0.00745 | 2.27e-05 | 0.00051 |
| p1_h2 | warm_up | T copper_centre | K | 30 | 307.951528 | -0.0418 | -1.36e-04 | -0.0041 |
| p1_h2 | warm_up | T plate_middle | K | 30 | 293.623343 | 0.00192 | 6.52e-06 | 0.00018 |
| p1_h2 | warm_up | T near_cold_face | K | 30 | 293.166368 | -0.000199 | -6.77e-07 | 1.6e-05 |
| p1_h2 | warm_up | T top_far | K | 30 | 293.810312 | 0.00443 | 1.51e-05 | 0.00043 |
| p1_h2 | warm_up | T copper_centre | K | 60 | 314.766258 | -0.0498 | -1.58e-04 | -0.0054 |
| p1_h2 | warm_up | T plate_middle | K | 60 | 295.415372 | 0.00495 | 1.68e-05 | 0.00052 |
| p1_h2 | warm_up | T near_cold_face | K | 60 | 293.408659 | -0.000114 | -3.88e-07 | 0.00011 |
| p1_h2 | warm_up | T top_far | K | 60 | 296.224613 | 0.00957 | 3.23e-05 | 0.00093 |
| p1_h2 | warm_up | T copper_centre | K | 90 | 319.932666 | -0.0532 | -1.66e-04 | -0.0059 |
| p1_h2 | warm_up | T plate_middle | K | 90 | 297.673795 | 0.00672 | 2.26e-05 | 0.00065 |
| p1_h2 | warm_up | T near_cold_face | K | 90 | 293.883831 | 0.000427 | 1.45e-06 | 0.00017 |
| p1_h2 | warm_up | T top_far | K | 90 | 299.128398 | 0.0117 | 3.91e-05 | 0.0011 |
| p1_h2 | warm_up | T copper_centre | K | 120 | 324.284407 | -0.0551 | -1.70e-04 | -0.0066 |
| p1_h2 | warm_up | T plate_middle | K | 120 | 299.969017 | 0.00743 | 2.48e-05 | 0.00088 |
| p1_h2 | warm_up | T near_cold_face | K | 120 | 294.439573 | 0.000763 | 2.59e-06 | 0.0003 |
| p1_h2 | warm_up | T top_far | K | 120 | 301.979699 | 0.0123 | 4.07e-05 | 0.0012 |
| p1_h2 | warm_up | T copper_centre | K | 150 | 328.080321 | -0.0564 | -1.72e-04 | -0.0069 |
| p1_h2 | warm_up | T plate_middle | K | 150 | 302.140129 | 0.00738 | 2.44e-05 | 0.00079 |
| p1_h2 | warm_up | T near_cold_face | K | 150 | 294.994259 | 0.000831 | 2.82e-06 | 0.00028 |
| p1_h2 | warm_up | T top_far | K | 150 | 304.627001 | 0.0121 | 3.98e-05 | 0.0011 |
| p1_h2 | warm_up | T copper_centre | K | 180 | 331.439201 | -0.0575 | -1.73e-04 | -0.0072 |
| p1_h2 | warm_up | T plate_middle | K | 180 | 304.133699 | 0.00702 | 2.31e-05 | 0.00066 |
| p1_h2 | warm_up | T near_cold_face | K | 180 | 295.515386 | 0.000787 | 2.66e-06 | 0.00024 |
| p1_h2 | warm_up | T top_far | K | 180 | 307.035399 | 0.0117 | 3.81e-05 | 0.00098 |
| p1_h2 | warm_up | T copper_centre | K | 210 | 334.430579 | -0.0581 | -1.74e-04 | -0.0069 |
| p1_h2 | warm_up | T plate_middle | K | 210 | 305.940071 | 0.00658 | 2.15e-05 | 0.00064 |
| p1_h2 | warm_up | T near_cold_face | K | 210 | 295.992481 | 0.000686 | 2.32e-06 | 0.00019 |
| p1_h2 | warm_up | T top_far | K | 210 | 309.20791 | 0.0113 | 3.65e-05 | 0.001 |
| p1_h2 | warm_up | T copper_centre | K | 240 | 337.102659 | -0.0591 | -1.75e-04 | -0.0072 |
| p1_h2 | warm_up | T plate_middle | K | 240 | 307.566806 | 0.00608 | 1.98e-05 | 0.00056 |
| p1_h2 | warm_up | T near_cold_face | K | 240 | 296.424189 | 0.000587 | 1.98e-06 | 0.00017 |
| p1_h2 | warm_up | T top_far | K | 240 | 311.160202 | 0.0107 | 3.45e-05 | 0.00093 |
| p1_h2 | warm_up | T copper_centre | K | 270 | 339.492893 | -0.0598 | -1.76e-04 | -0.0073 |
| p1_h2 | warm_up | T plate_middle | K | 270 | 309.02756 | 0.00568 | 1.84e-05 | 0.00055 |
| p1_h2 | warm_up | T near_cold_face | K | 270 | 296.812719 | 0.000507 | 1.71e-06 | 0.00016 |
| p1_h2 | warm_up | T top_far | K | 270 | 312.911519 | 0.0103 | 3.30e-05 | 0.00091 |
| p1_h2 | warm_up | T copper_centre | K | 300 | 341.632437 | -0.0604 | -1.77e-04 | -0.0074 |
| p1_h2 | warm_up | T plate_middle | K | 300 | 310.337492 | 0.00532 | 1.71e-05 | 0.00049 |
| p1_h2 | warm_up | T near_cold_face | K | 300 | 297.161502 | 0.00044 | 1.48e-06 | 0.00015 |
| p1_h2 | warm_up | T top_far | K | 300 | 314.481258 | 0.00995 | 3.16e-05 | 0.00084 |
| p1_h4 | steady | T max | K |  | 360.562933 | -0.128 | -3.56e-04 | -0.0087 |
| p1_h4 | steady | T min | K |  | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p1_h4 | steady | heat flow cold | W |  | 15.5818047 | 0.00088 | 5.65e-05 | 9.2e-05 |
| p1_h4 | steady | heat flow top | W |  | 4.4181953 | -0.00088 | -1.99e-04 | -9.2e-05 |
| p1_h4 | warm_up | heat flow cold | W | 299.5 | 8.87025289 | 0.00269 | 3.03e-04 | 0.00026 |
| p1_h4 | warm_up | heat flow top | W | 299.5 | 2.90578711 | -6.64e-05 | -2.28e-05 | -4.6e-05 |
| p1_h4 | steady | heat flow cold + top | W |  | 20 | -1.71e-13 | -8.53e-15 |  |
| p1_h4 | steady | T copper_centre | K |  | 359.919996 | -0.134 | -3.73e-04 | -0.0085 |
| p1_h4 | steady | T plate_middle | K |  | 321.593216 | 0.00314 | 9.75e-06 | 0.00021 |
| p1_h4 | steady | T near_cold_face | K |  | 300.16306 | 0.00217 | 7.22e-06 | 5.5e-05 |
| p1_h4 | steady | T top_far | K |  | 327.972759 | 0.0164 | 5.00e-05 | 0.00051 |
| p1_h4 | warm_up | T copper_centre | K | 30 | 307.91053 | -0.0828 | -2.69e-04 | -0.0041 |
| p1_h4 | warm_up | T plate_middle | K | 30 | 293.621419 | -8.15e-06 | -2.78e-08 | 0.00018 |
| p1_h4 | warm_up | T near_cold_face | K | 30 | 293.166059 | -0.000508 | -1.73e-06 | 1.6e-05 |
| p1_h4 | warm_up | T top_far | K | 30 | 293.806939 | 0.00105 | 3.59e-06 | 0.00043 |
| p1_h4 | warm_up | T copper_centre | K | 60 | 314.714002 | -0.102 | -3.24e-04 | -0.0054 |
| p1_h4 | warm_up | T plate_middle | K | 60 | 295.416273 | 0.00585 | 1.98e-05 | 0.00052 |
| p1_h4 | warm_up | T near_cold_face | K | 60 | 293.409232 | 0.000459 | 1.57e-06 | 0.00011 |
| p1_h4 | warm_up | T top_far | K | 60 | 296.225807 | 0.0108 | 3.63e-05 | 0.00093 |
| p1_h4 | warm_up | T copper_centre | K | 90 | 319.876291 | -0.11 | -3.42e-04 | -0.0059 |
| p1_h4 | warm_up | T plate_middle | K | 90 | 297.677131 | 0.0101 | 3.38e-05 | 0.00065 |
| p1_h4 | warm_up | T near_cold_face | K | 90 | 293.885693 | 0.00229 | 7.79e-06 | 0.00017 |
| p1_h4 | warm_up | T top_far | K | 90 | 299.132888 | 0.0162 | 5.41e-05 | 0.0011 |
| p1_h4 | warm_up | T copper_centre | K | 120 | 324.226125 | -0.113 | -3.50e-04 | -0.0066 |
| p1_h4 | warm_up | T plate_middle | K | 120 | 299.973723 | 0.0121 | 4.04e-05 | 0.00088 |
| p1_h4 | warm_up | T near_cold_face | K | 120 | 294.442221 | 0.00341 | 1.16e-05 | 0.0003 |
| p1_h4 | warm_up | T top_far | K | 120 | 301.986096 | 0.0187 | 6.19e-05 | 0.0012 |
| p1_h4 | warm_up | T copper_centre | K | 150 | 328.020958 | -0.116 | -3.53e-04 | -0.0069 |
| p1_h4 | warm_up | T plate_middle | K | 150 | 302.145447 | 0.0127 | 4.20e-05 | 0.00079 |
| p1_h4 | warm_up | T near_cold_face | K | 150 | 294.997302 | 0.00387 | 1.31e-05 | 0.00028 |
| p1_h4 | warm_up | T top_far | K | 150 | 304.634577 | 0.0197 | 6.47e-05 | 0.0011 |
| p1_h4 | warm_up | T copper_centre | K | 180 | 331.379118 | -0.118 | -3.55e-04 | -0.0072 |
| p1_h4 | warm_up | T plate_middle | K | 180 | 304.13919 | 0.0125 | 4.11e-05 | 0.00066 |
| p1_h4 | warm_up | T near_cold_face | K | 180 | 295.518599 | 0.004 | 1.35e-05 | 0.00024 |
| p1_h4 | warm_up | T top_far | K | 180 | 307.043756 | 0.0201 | 6.53e-05 | 0.00098 |
| p1_h4 | warm_up | T copper_centre | K | 210 | 334.369944 | -0.119 | -3.55e-04 | -0.0069 |
| p1_h4 | warm_up | T plate_middle | K | 210 | 305.9455 | 0.012 | 3.93e-05 | 0.00064 |
| p1_h4 | warm_up | T near_cold_face | K | 210 | 295.995745 | 0.00395 | 1.33e-05 | 0.00019 |
| p1_h4 | warm_up | T top_far | K | 210 | 309.216811 | 0.0202 | 6.53e-05 | 0.001 |
| p1_h4 | warm_up | T copper_centre | K | 240 | 337.041552 | -0.12 | -3.56e-04 | -0.0072 |
| p1_h4 | warm_up | T plate_middle | K | 240 | 307.572054 | 0.0113 | 3.68e-05 | 0.00056 |
| p1_h4 | warm_up | T near_cold_face | K | 240 | 296.427444 | 0.00384 | 1.30e-05 | 0.00017 |
| p1_h4 | warm_up | T top_far | K | 240 | 311.169495 | 0.02 | 6.44e-05 | 0.00093 |
| p1_h4 | warm_up | T copper_centre | K | 270 | 339.431353 | -0.121 | -3.57e-04 | -0.0073 |
| p1_h4 | warm_up | T plate_middle | K | 270 | 309.032571 | 0.0107 | 3.46e-05 | 0.00055 |
| p1_h4 | warm_up | T near_cold_face | K | 270 | 296.815936 | 0.00372 | 1.25e-05 | 0.00016 |
| p1_h4 | warm_up | T top_far | K | 270 | 312.921101 | 0.0199 | 6.36e-05 | 0.00091 |
| p1_h4 | warm_up | T copper_centre | K | 300 | 341.570484 | -0.122 | -3.58e-04 | -0.0074 |
| p1_h4 | warm_up | T plate_middle | K | 300 | 310.342243 | 0.0101 | 3.24e-05 | 0.00049 |
| p1_h4 | warm_up | T near_cold_face | K | 300 | 297.164666 | 0.00361 | 1.21e-05 | 0.00015 |
| p1_h4 | warm_up | T top_far | K | 300 | 314.491052 | 0.0197 | 6.28e-05 | 0.00084 |
| p2_h2 | steady | T max | K |  | 360.694444 | 0.00306 | 8.50e-06 | -0.0087 |
| p2_h2 | steady | T min | K |  | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p2_h2 | steady | heat flow cold | W |  | 15.5808977 | -2.71e-05 | -1.74e-06 | 9.2e-05 |
| p2_h2 | steady | heat flow top | W |  | 4.41910228 | 2.71e-05 | 6.13e-06 | -9.2e-05 |
| p2_h2 | warm_up | heat flow cold | W | 299.5 | 8.86684009 | -0.000726 | -8.19e-05 | 0.00026 |
| p2_h2 | warm_up | heat flow top | W | 299.5 | 2.90570547 | -0.000148 | -5.09e-05 | -4.6e-05 |
| p2_h2 | steady | heat flow cold + top | W |  | 20 | 2.36e-11 | 1.18e-12 |  |
| p2_h2 | steady | T copper_centre | K |  | 360.057389 | 0.00318 | 8.85e-06 | -0.0085 |
| p2_h2 | steady | T plate_middle | K |  | 321.589983 | -9.67e-05 | -3.01e-07 | 0.00021 |
| p2_h2 | steady | T near_cold_face | K |  | 300.160878 | -1.44e-05 | -4.79e-08 | 5.5e-05 |
| p2_h2 | steady | T top_far | K |  | 327.956172 | -0.000195 | -5.95e-07 | 0.00051 |
| p2_h2 | warm_up | T copper_centre | K | 30 | 307.991519 | -0.00183 | -5.95e-06 | -0.0041 |
| p2_h2 | warm_up | T plate_middle | K | 30 | 293.622281 | 0.000853 | 2.91e-06 | 0.00018 |
| p2_h2 | warm_up | T near_cold_face | K | 30 | 293.166692 | 0.000125 | 4.26e-07 | 1.6e-05 |
| p2_h2 | warm_up | T top_far | K | 30 | 293.807045 | 0.00116 | 3.95e-06 | 0.00043 |
| p2_h2 | warm_up | T copper_centre | K | 60 | 314.816292 | 0.000276 | 8.78e-07 | -0.0054 |
| p2_h2 | warm_up | T plate_middle | K | 60 | 295.410949 | 0.000528 | 1.79e-06 | 0.00052 |
| p2_h2 | warm_up | T near_cold_face | K | 60 | 293.409024 | 0.000251 | 8.57e-07 | 0.00011 |
| p2_h2 | warm_up | T top_far | K | 60 | 296.215621 | 0.000581 | 1.96e-06 | 0.00093 |
| p2_h2 | warm_up | T copper_centre | K | 90 | 319.986722 | 0.000852 | 2.66e-06 | -0.0059 |
| p2_h2 | warm_up | T plate_middle | K | 90 | 297.667514 | 0.000442 | 1.48e-06 | 0.00065 |
| p2_h2 | warm_up | T near_cold_face | K | 90 | 293.883718 | 0.000314 | 1.07e-06 | 0.00017 |
| p2_h2 | warm_up | T top_far | K | 90 | 299.116962 | 0.000266 | 8.89e-07 | 0.0011 |
| p2_h2 | warm_up | T copper_centre | K | 120 | 324.340584 | 0.00103 | 3.17e-06 | -0.0066 |
| p2_h2 | warm_up | T plate_middle | K | 120 | 299.96189 | 0.000299 | 9.97e-07 | 0.00088 |
| p2_h2 | warm_up | T near_cold_face | K | 120 | 294.439099 | 0.000288 | 9.78e-07 | 0.0003 |
| p2_h2 | warm_up | T top_far | K | 120 | 301.967388 | -2.94e-05 | -9.72e-08 | 0.0012 |
| p2_h2 | warm_up | T copper_centre | K | 150 | 328.137877 | 0.00116 | 3.54e-06 | -0.0069 |
| p2_h2 | warm_up | T plate_middle | K | 150 | 302.132721 | -2.38e-05 | -7.89e-08 | 0.00079 |
| p2_h2 | warm_up | T near_cold_face | K | 150 | 294.993587 | 0.000159 | 5.37e-07 | 0.00028 |
| p2_h2 | warm_up | T top_far | K | 150 | 304.61447 | -0.000397 | -1.30e-06 | 0.0011 |
| p2_h2 | warm_up | T copper_centre | K | 180 | 331.497787 | 0.00111 | 3.35e-06 | -0.0072 |
| p2_h2 | warm_up | T plate_middle | K | 180 | 304.126303 | -0.000374 | -1.23e-06 | 0.00066 |
| p2_h2 | warm_up | T near_cold_face | K | 180 | 295.514624 | 2.44e-05 | 8.24e-08 | 0.00024 |
| p2_h2 | warm_up | T top_far | K | 180 | 307.022933 | -0.000759 | -2.47e-06 | 0.00098 |
| p2_h2 | warm_up | T copper_centre | K | 210 | 334.490008 | 0.00128 | 3.84e-06 | -0.0069 |
| p2_h2 | warm_up | T plate_middle | K | 210 | 305.932829 | -0.000658 | -2.15e-06 | 0.00064 |
| p2_h2 | warm_up | T near_cold_face | K | 210 | 295.991688 | -0.000106 | -3.59e-07 | 0.00019 |
| p2_h2 | warm_up | T top_far | K | 210 | 309.195634 | -0.000996 | -3.22e-06 | 0.001 |
| p2_h2 | warm_up | T copper_centre | K | 240 | 337.162822 | 0.0011 | 3.27e-06 | -0.0072 |
| p2_h2 | warm_up | T plate_middle | K | 240 | 307.559782 | -0.00094 | -3.06e-06 | 0.00056 |
| p2_h2 | warm_up | T near_cold_face | K | 240 | 296.423398 | -0.000204 | -6.88e-07 | 0.00017 |
| p2_h2 | warm_up | T top_far | K | 240 | 311.148169 | -0.00129 | -4.14e-06 | 0.00093 |
| p2_h2 | warm_up | T copper_centre | K | 270 | 339.553715 | 0.00106 | 3.13e-06 | -0.0073 |
| p2_h2 | warm_up | T plate_middle | K | 270 | 309.020778 | -0.0011 | -3.57e-06 | 0.00055 |
| p2_h2 | warm_up | T near_cold_face | K | 270 | 296.811946 | -0.000266 | -8.95e-07 | 0.00016 |
| p2_h2 | warm_up | T top_far | K | 270 | 312.899747 | -0.00145 | -4.63e-06 | 0.00091 |
| p2_h2 | warm_up | T copper_centre | K | 300 | 341.693863 | 0.00101 | 2.96e-06 | -0.0074 |
| p2_h2 | warm_up | T plate_middle | K | 300 | 310.330956 | -0.00122 | -3.93e-06 | 0.00049 |
| p2_h2 | warm_up | T near_cold_face | K | 300 | 297.160755 | -0.000306 | -1.03e-06 | 0.00015 |
| p2_h2 | warm_up | T top_far | K | 300 | 314.469749 | -0.00156 | -4.97e-06 | 0.00084 |
| p2_h4_dt05 | steady | T max | K |  | 360.684927 | -0.00645 | -1.79e-05 | -0.0087 |
| p2_h4_dt05 | steady | T min | K |  | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p2_h4_dt05 | steady | heat flow cold | W |  | 15.5810041 | 7.93e-05 | 5.09e-06 | 9.2e-05 |
| p2_h4_dt05 | steady | heat flow top | W |  | 4.41899588 | -7.93e-05 | -1.79e-05 | -9.2e-05 |
| p2_h4_dt05 | warm_up | heat flow cold | W | 299.75 | 8.873325 | -0.000375 | -4.22e-05 | 0.00026 |
| p2_h4_dt05 | warm_up | heat flow top | W | 299.75 | 2.90704691 | -0.00019 | -6.52e-05 | -4.6e-05 |
| p2_h4_dt05 | steady | heat flow cold + top | W |  | 20 | -1.2e-11 | -6.02e-13 |  |
| p2_h4_dt05 | steady | T copper_centre | K |  | 360.047876 | -0.00633 | -1.76e-05 | -0.0085 |
| p2_h4_dt05 | steady | T plate_middle | K |  | 321.589733 | -0.000347 | -1.08e-06 | 0.00021 |
| p2_h4_dt05 | steady | T near_cold_face | K |  | 300.160896 | 3.58e-06 | 1.19e-08 | 5.5e-05 |
| p2_h4_dt05 | steady | T top_far | K |  | 327.956845 | 0.000479 | 1.46e-06 | 0.00051 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 30 | 307.988082 | -0.00527 | -1.71e-05 | -0.0041 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 30 | 293.621584 | 0.000156 | 5.33e-07 | 0.00018 |
| p2_h4_dt05 | warm_up | T near_cold_face | K | 30 | 293.166533 | -3.42e-05 | -1.17e-07 | 1.6e-05 |
| p2_h4_dt05 | warm_up | T top_far | K | 30 | 293.806907 | 0.00102 | 3.48e-06 | 0.00043 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 60 | 314.810322 | -0.00569 | -1.81e-05 | -0.0054 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 60 | 295.410897 | 0.000476 | 1.61e-06 | 0.00052 |
| p2_h4_dt05 | warm_up | T near_cold_face | K | 60 | 293.408937 | 0.000164 | 5.60e-07 | 0.00011 |
| p2_h4_dt05 | warm_up | T top_far | K | 60 | 296.216579 | 0.00154 | 5.19e-06 | 0.00093 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 90 | 319.979938 | -0.00593 | -1.85e-05 | -0.0059 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 90 | 297.66773 | 0.000658 | 2.21e-06 | 0.00065 |
| p2_h4_dt05 | warm_up | T near_cold_face | K | 90 | 293.883724 | 0.00032 | 1.09e-06 | 0.00017 |
| p2_h4_dt05 | warm_up | T top_far | K | 90 | 299.118224 | 0.00153 | 5.11e-06 | 0.0011 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 120 | 324.333375 | -0.00618 | -1.91e-05 | -0.0066 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 120 | 299.962187 | 0.000595 | 1.99e-06 | 0.00088 |
| p2_h4_dt05 | warm_up | T near_cold_face | K | 120 | 294.439147 | 0.000336 | 1.14e-06 | 0.0003 |
| p2_h4_dt05 | warm_up | T top_far | K | 120 | 301.968715 | 0.0013 | 4.30e-06 | 0.0012 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 150 | 328.130382 | -0.00633 | -1.93e-05 | -0.0069 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 150 | 302.13302 | 0.000275 | 9.11e-07 | 0.00079 |
| p2_h4_dt05 | warm_up | T near_cold_face | K | 150 | 294.99365 | 0.000222 | 7.53e-07 | 0.00028 |
| p2_h4_dt05 | warm_up | T top_far | K | 150 | 304.615784 | 0.000917 | 3.01e-06 | 0.0011 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 180 | 331.490071 | -0.00661 | -1.99e-05 | -0.0072 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 180 | 304.126574 | -0.000103 | -3.39e-07 | 0.00066 |
| p2_h4_dt05 | warm_up | T near_cold_face | K | 180 | 295.514692 | 9.22e-05 | 3.12e-07 | 0.00024 |
| p2_h4_dt05 | warm_up | T top_far | K | 180 | 307.024208 | 0.000516 | 1.68e-06 | 0.00098 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 210 | 334.482107 | -0.00662 | -1.98e-05 | -0.0069 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 210 | 305.933062 | -0.000425 | -1.39e-06 | 0.00064 |
| p2_h4_dt05 | warm_up | T near_cold_face | K | 210 | 295.991756 | -3.87e-05 | -1.31e-07 | 0.00019 |
| p2_h4_dt05 | warm_up | T top_far | K | 210 | 309.196863 | 0.000233 | 7.54e-07 | 0.001 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 240 | 337.154759 | -0.00696 | -2.06e-05 | -0.0072 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 240 | 307.559975 | -0.000747 | -2.43e-06 | 0.00056 |
| p2_h4_dt05 | warm_up | T near_cold_face | K | 240 | 296.423463 | -0.000138 | -4.67e-07 | 0.00017 |
| p2_h4_dt05 | warm_up | T top_far | K | 240 | 311.149351 | -0.000106 | -3.41e-07 | 0.00093 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 270 | 339.54551 | -0.00714 | -2.10e-05 | -0.0073 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 270 | 309.020933 | -0.000949 | -3.07e-06 | 0.00055 |
| p2_h4_dt05 | warm_up | T near_cold_face | K | 270 | 296.812009 | -0.000203 | -6.84e-07 | 0.00016 |
| p2_h4_dt05 | warm_up | T top_far | K | 270 | 312.900885 | -0.000309 | -9.89e-07 | 0.00091 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 300 | 341.68553 | -0.00732 | -2.14e-05 | -0.0074 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 300 | 310.331075 | -0.0011 | -3.54e-06 | 0.00049 |
| p2_h4_dt05 | warm_up | T near_cold_face | K | 300 | 297.160815 | -0.000246 | -8.28e-07 | 0.00015 |
| p2_h4_dt05 | warm_up | T top_far | K | 300 | 314.470846 | -0.000466 | -1.48e-06 | 0.00084 |
