<!-- Written by compare.py; do not edit by hand. -->

| run | degree | cells | unknowns | time_steps | elapsed_s |
| --- | --- | --- | --- | --- | --- |
| heat_interface_comsol | P2 | 4158 | 15302 | 300 | 12.4 |
| p1_h1 | P1 | 231905 | 89746 | 300 | 82.3 |
| p1_h2 | P1 | 30740 | 13846 | 300 | 10.4 |
| p1_h4 | P1 | 4158 | 2476 | 300 | 7.4 |
| p2_h2 | P2 | 30740 | 96874 | 300 | 58.6 |
| p2_h4_dt05 | P2 | 4158 | 15302 | 600 | 12.6 |

Stationary diagonal (0, 0, 5 mm) to (40, 40, 5 mm), Omphys - COMSOL Extremely fine at COMSOL's points:

| run | points | max_abs_difference_K | x_at_max_m | rms_difference_K | comsol_spread_max_abs_K | comsol_spread_rms_K |
| --- | --- | --- | --- | --- | --- | --- |
| heat_interface_comsol | 81 | 0.305 | 0.0205 | 0.0448 | 0.139 | 0.0172 |
| p1_h1 | 81 | 0.225 | 0.0205 | 0.0333 | 0.139 | 0.0172 |
| p1_h2 | 81 | 0.408 | 0.0205 | 0.0972 | 0.139 | 0.0172 |
| p1_h4 | 81 | 0.659 | 0.0215 | 0.19 | 0.139 | 0.0172 |
| p2_h2 | 81 | 0.162 | 0.0205 | 0.0186 | 0.139 | 0.0172 |
| p2_h4_dt05 | 81 | 0.305 | 0.0205 | 0.0448 | 0.139 | 0.0172 |

| run | study | quantity | unit | time_s | omphys | comsol | difference | relative_error | comsol_spread |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| heat_interface_comsol | steady | T max | K |  | 360.684927 | 360.697845 | -0.0129 | -3.58e-05 | -0.0065 |
| heat_interface_comsol | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| heat_interface_comsol | steady | heat flow cold | W |  | 15.5810041 | 15.5808549 | 0.000149 | 9.58e-06 | 7e-05 |
| heat_interface_comsol | steady | heat flow top | W |  | 4.41899588 | 4.4191451 | -0.000149 | -3.38e-05 | -7e-05 |
| heat_interface_comsol | steady | heat flow joint from copper into steel | W |  | 19.3332717 | 19.3331401 | 0.000132 | 6.81e-06 | 6.7e-05 |
| heat_interface_comsol | steady | heat flow joint from steel into copper | W |  | -19.3332717 | -19.3331401 | -0.000132 | -6.81e-06 | -6.7e-05 |
| heat_interface_comsol | warm_up | heat flow cold | W | 299.5 | 8.86713453 | 8.86730792 | -0.000173 | -1.96e-05 | 0.00021 |
| heat_interface_comsol | warm_up | heat flow top | W | 299.5 | 2.90564999 | 2.90587118 | -0.000221 | -7.61e-05 | -3e-05 |
| heat_interface_comsol | warm_up | heat flow joint from copper into steel | W | 299.5 | 18.5849276 | 18.5848285 | 9.91e-05 | 5.33e-06 | 0.0001 |
| heat_interface_comsol | warm_up | heat flow joint from steel into copper | W | 299.5 | -18.5849276 | -18.5848285 | -9.91e-05 | -5.33e-06 | -0.0001 |
| heat_interface_comsol | steady | heat flow cold + top | W |  | 20 | 20 | -2.61e-12 | -1.31e-13 |  |
| heat_interface_comsol | steady | T copper_centre | K |  | 360.047876 | 360.06083 | -0.013 | -3.60e-05 | -0.0066 |
| heat_interface_comsol | steady | T copper_corner | K |  | 357.995167 | 357.996107 | -0.00094 | -2.62e-06 | -0.0015 |
| heat_interface_comsol | steady | T steel_corner | K |  | 354.871404 | 354.667843 | 0.204 | 5.74e-04 | -0.0088 |
| heat_interface_comsol | steady | T plate_middle | K |  | 321.589733 | 321.589892 | -0.000159 | -4.93e-07 | 0.00019 |
| heat_interface_comsol | warm_up | T copper_centre | K | 30 | 307.986597 | 307.996646 | -0.01 | -3.26e-05 | -0.0033 |
| heat_interface_comsol | warm_up | T copper_corner | K | 30 | 306.385301 | 306.386567 | -0.00127 | -4.13e-06 | 0.00032 |
| heat_interface_comsol | warm_up | T steel_corner | K | 30 | 304.067564 | 303.912304 | 0.155 | 5.11e-04 | -0.0061 |
| heat_interface_comsol | warm_up | T plate_middle | K | 30 | 293.622085 | 293.621272 | 0.000813 | 2.77e-06 | 0.00016 |
| heat_interface_comsol | warm_up | T copper_centre | K | 60 | 314.809883 | 314.820449 | -0.0106 | -3.36e-05 | -0.0044 |
| heat_interface_comsol | warm_up | T copper_corner | K | 60 | 313.052173 | 313.052898 | -0.000725 | -2.31e-06 | -0.00027 |
| heat_interface_comsol | warm_up | T steel_corner | K | 60 | 310.457394 | 310.285057 | 0.172 | 5.55e-04 | -0.0069 |
| heat_interface_comsol | warm_up | T plate_middle | K | 60 | 295.410984 | 295.410013 | 0.000971 | 3.29e-06 | 0.00041 |
| heat_interface_comsol | warm_up | T copper_centre | K | 90 | 319.979687 | 319.990609 | -0.0109 | -3.41e-05 | -0.0047 |
| heat_interface_comsol | warm_up | T copper_corner | K | 90 | 318.162522 | 318.163194 | -0.000671 | -2.11e-06 | -0.00039 |
| heat_interface_comsol | warm_up | T steel_corner | K | 90 | 315.461123 | 315.28237 | 0.179 | 5.67e-04 | -0.0072 |
| heat_interface_comsol | warm_up | T plate_middle | K | 90 | 297.667688 | 297.666646 | 0.00104 | 3.50e-06 | 0.00043 |
| heat_interface_comsol | warm_up | T copper_centre | K | 120 | 324.33319 | 324.344539 | -0.0113 | -3.50e-05 | -0.005 |
| heat_interface_comsol | warm_up | T copper_corner | K | 120 | 322.481465 | 322.482312 | -0.000847 | -2.63e-06 | -0.00052 |
| heat_interface_comsol | warm_up | T steel_corner | K | 120 | 319.718017 | 319.535735 | 0.182 | 5.70e-04 | -0.0074 |
| heat_interface_comsol | warm_up | T plate_middle | K | 120 | 299.962108 | 299.961135 | 0.000973 | 3.24e-06 | 0.00046 |
| heat_interface_comsol | warm_up | T copper_centre | K | 150 | 328.130231 | 328.141803 | -0.0116 | -3.53e-05 | -0.0051 |
| heat_interface_comsol | warm_up | T copper_corner | K | 150 | 326.253617 | 326.25451 | -0.000893 | -2.74e-06 | -0.00055 |
| heat_interface_comsol | warm_up | T steel_corner | K | 150 | 323.445511 | 323.260632 | 0.185 | 5.72e-04 | -0.0074 |
| heat_interface_comsol | warm_up | T plate_middle | K | 150 | 302.132937 | 302.132288 | 0.000648 | 2.15e-06 | 0.00046 |
| heat_interface_comsol | warm_up | T copper_centre | K | 180 | 331.489941 | 331.501987 | -0.012 | -3.63e-05 | -0.0053 |
| heat_interface_comsol | warm_up | T copper_corner | K | 180 | 329.593341 | 329.594558 | -0.00122 | -3.69e-06 | -0.0007 |
| heat_interface_comsol | warm_up | T steel_corner | K | 180 | 326.749394 | 326.562708 | 0.187 | 5.72e-04 | -0.0076 |
| heat_interface_comsol | warm_up | T plate_middle | K | 180 | 304.126497 | 304.126179 | 0.000317 | 1.04e-06 | 0.0005 |
| heat_interface_comsol | warm_up | T copper_centre | K | 210 | 334.481994 | 334.494458 | -0.0125 | -3.73e-05 | -0.0057 |
| heat_interface_comsol | warm_up | T copper_corner | K | 210 | 332.56843 | 332.569939 | -0.00151 | -4.54e-06 | -0.0011 |
| heat_interface_comsol | warm_up | T steel_corner | K | 210 | 329.69407 | 329.505874 | 0.188 | 5.71e-04 | -0.008 |
| heat_interface_comsol | warm_up | T plate_middle | K | 210 | 305.932993 | 305.933066 | -7.23e-05 | -2.36e-07 | 0.00042 |
| heat_interface_comsol | warm_up | T copper_centre | K | 240 | 337.154661 | 337.167356 | -0.0127 | -3.77e-05 | -0.0056 |
| heat_interface_comsol | warm_up | T copper_corner | K | 240 | 335.226293 | 335.227924 | -0.00163 | -4.87e-06 | -0.00093 |
| heat_interface_comsol | warm_up | T steel_corner | K | 240 | 332.325396 | 332.135754 | 0.19 | 5.71e-04 | -0.0079 |
| heat_interface_comsol | warm_up | T plate_middle | K | 240 | 307.559914 | 307.560267 | -0.000353 | -1.15e-06 | 0.00045 |
| heat_interface_comsol | warm_up | T copper_centre | K | 270 | 339.545424 | 339.558494 | -0.0131 | -3.85e-05 | -0.0058 |
| heat_interface_comsol | warm_up | T copper_corner | K | 270 | 337.603962 | 337.605868 | -0.00191 | -5.65e-06 | -0.0011 |
| heat_interface_comsol | warm_up | T steel_corner | K | 270 | 334.679594 | 334.488834 | 0.191 | 5.70e-04 | -0.0081 |
| heat_interface_comsol | warm_up | T plate_middle | K | 270 | 309.02088 | 309.021506 | -0.000627 | -2.03e-06 | 0.00038 |
| heat_interface_comsol | warm_up | T copper_centre | K | 300 | 341.685454 | 341.698639 | -0.0132 | -3.86e-05 | -0.0058 |
| heat_interface_comsol | warm_up | T copper_corner | K | 300 | 339.732334 | 339.734266 | -0.00193 | -5.69e-06 | -0.001 |
| heat_interface_comsol | warm_up | T steel_corner | K | 300 | 336.78707 | 336.595097 | 0.192 | 5.70e-04 | -0.008 |
| heat_interface_comsol | warm_up | T plate_middle | K | 300 | 310.331028 | 310.331744 | -0.000716 | -2.31e-06 | 0.00042 |
| p1_h1 | steady | T max | K |  | 360.675846 | 360.697845 | -0.022 | -6.10e-05 | -0.0065 |
| p1_h1 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p1_h1 | steady | heat flow cold | W |  | 15.5810616 | 15.5808549 | 0.000207 | 1.33e-05 | 7e-05 |
| p1_h1 | steady | heat flow top | W |  | 4.41893837 | 4.4191451 | -0.000207 | -4.68e-05 | -7e-05 |
| p1_h1 | steady | heat flow joint from copper into steel | W |  | 19.3333767 | 19.3331401 | 0.000237 | 1.22e-05 | 6.7e-05 |
| p1_h1 | steady | heat flow joint from steel into copper | W |  | -19.3333767 | -19.3331401 | -0.000237 | -1.22e-05 | -6.7e-05 |
| p1_h1 | warm_up | heat flow cold | W | 299.5 | 8.86734146 | 8.86730792 | 3.35e-05 | 3.78e-06 | 0.00021 |
| p1_h1 | warm_up | heat flow top | W | 299.5 | 2.90567004 | 2.90587118 | -0.000201 | -6.92e-05 | -3e-05 |
| p1_h1 | warm_up | heat flow joint from copper into steel | W | 299.5 | 18.5850515 | 18.5848285 | 0.000223 | 1.20e-05 | 0.0001 |
| p1_h1 | warm_up | heat flow joint from steel into copper | W | 299.5 | -18.5850515 | -18.5848285 | -0.000223 | -1.20e-05 | -0.0001 |
| p1_h1 | steady | heat flow cold + top | W |  | 20 | 20 | -4.33e-11 | -2.16e-12 |  |
| p1_h1 | steady | T copper_centre | K |  | 360.038138 | 360.06083 | -0.0227 | -6.30e-05 | -0.0066 |
| p1_h1 | steady | T copper_corner | K |  | 357.958788 | 357.996107 | -0.0373 | -1.04e-04 | -0.0015 |
| p1_h1 | steady | T steel_corner | K |  | 354.728366 | 354.667843 | 0.0605 | 1.71e-04 | -0.0088 |
| p1_h1 | steady | T plate_middle | K |  | 321.590625 | 321.589892 | 0.000734 | 2.28e-06 | 0.00019 |
| p1_h1 | warm_up | T copper_centre | K | 30 | 307.980627 | 307.996646 | -0.016 | -5.20e-05 | -0.0033 |
| p1_h1 | warm_up | T copper_corner | K | 30 | 306.359649 | 306.386567 | -0.0269 | -8.79e-05 | 0.00032 |
| p1_h1 | warm_up | T steel_corner | K | 30 | 303.959349 | 303.912304 | 0.047 | 1.55e-04 | -0.0061 |
| p1_h1 | warm_up | T plate_middle | K | 30 | 293.622599 | 293.621272 | 0.00133 | 4.52e-06 | 0.00016 |
| p1_h1 | warm_up | T copper_centre | K | 60 | 314.802485 | 314.820449 | -0.018 | -5.71e-05 | -0.0044 |
| p1_h1 | warm_up | T copper_corner | K | 60 | 313.022793 | 313.052898 | -0.0301 | -9.62e-05 | -0.00027 |
| p1_h1 | warm_up | T steel_corner | K | 60 | 310.336944 | 310.285057 | 0.0519 | 1.67e-04 | -0.0069 |
| p1_h1 | warm_up | T plate_middle | K | 60 | 295.412183 | 295.410013 | 0.00217 | 7.35e-06 | 0.00041 |
| p1_h1 | warm_up | T copper_centre | K | 90 | 319.97174 | 319.990609 | -0.0189 | -5.90e-05 | -0.0047 |
| p1_h1 | warm_up | T copper_corner | K | 90 | 318.131683 | 318.163194 | -0.0315 | -9.90e-05 | -0.00039 |
| p1_h1 | warm_up | T steel_corner | K | 90 | 315.336036 | 315.28237 | 0.0537 | 1.70e-04 | -0.0072 |
| p1_h1 | warm_up | T plate_middle | K | 90 | 297.669245 | 297.666646 | 0.0026 | 8.73e-06 | 0.00043 |
| p1_h1 | warm_up | T copper_centre | K | 120 | 324.324977 | 324.344539 | -0.0196 | -6.03e-05 | -0.005 |
| p1_h1 | warm_up | T copper_corner | K | 120 | 322.449818 | 322.482312 | -0.0325 | -1.01e-04 | -0.00052 |
| p1_h1 | warm_up | T steel_corner | K | 120 | 319.590295 | 319.535735 | 0.0546 | 1.71e-04 | -0.0074 |
| p1_h1 | warm_up | T plate_middle | K | 120 | 299.963838 | 299.961135 | 0.0027 | 9.01e-06 | 0.00046 |
| p1_h1 | warm_up | T copper_centre | K | 150 | 328.121861 | 328.141803 | -0.0199 | -6.08e-05 | -0.0051 |
| p1_h1 | warm_up | T copper_corner | K | 150 | 326.221419 | 326.25451 | -0.0331 | -1.01e-04 | -0.00055 |
| p1_h1 | warm_up | T steel_corner | K | 150 | 323.315927 | 323.260632 | 0.0553 | 1.71e-04 | -0.0074 |
| p1_h1 | warm_up | T plate_middle | K | 150 | 302.134729 | 302.132288 | 0.00244 | 8.08e-06 | 0.00046 |
| p1_h1 | warm_up | T copper_centre | K | 180 | 331.481464 | 331.501987 | -0.0205 | -6.19e-05 | -0.0053 |
| p1_h1 | warm_up | T copper_corner | K | 180 | 329.560718 | 329.594558 | -0.0338 | -1.03e-04 | -0.0007 |
| p1_h1 | warm_up | T steel_corner | K | 180 | 326.618333 | 326.562708 | 0.0556 | 1.70e-04 | -0.0076 |
| p1_h1 | warm_up | T plate_middle | K | 180 | 304.128291 | 304.126179 | 0.00211 | 6.94e-06 | 0.0005 |
| p1_h1 | warm_up | T copper_centre | K | 210 | 334.473433 | 334.494458 | -0.021 | -6.29e-05 | -0.0057 |
| p1_h1 | warm_up | T copper_corner | K | 210 | 332.535453 | 332.569939 | -0.0345 | -1.04e-04 | -0.0011 |
| p1_h1 | warm_up | T steel_corner | K | 210 | 329.56176 | 329.505874 | 0.0559 | 1.70e-04 | -0.008 |
| p1_h1 | warm_up | T plate_middle | K | 210 | 305.93476 | 305.933066 | 0.00169 | 5.54e-06 | 0.00042 |
| p1_h1 | warm_up | T copper_centre | K | 240 | 337.146028 | 337.167356 | -0.0213 | -6.33e-05 | -0.0056 |
| p1_h1 | warm_up | T copper_corner | K | 240 | 335.193007 | 335.227924 | -0.0349 | -1.04e-04 | -0.00093 |
| p1_h1 | warm_up | T steel_corner | K | 240 | 332.191998 | 332.135754 | 0.0562 | 1.69e-04 | -0.0079 |
| p1_h1 | warm_up | T plate_middle | K | 240 | 307.561639 | 307.560267 | 0.00137 | 4.46e-06 | 0.00045 |
| p1_h1 | warm_up | T copper_centre | K | 270 | 339.536725 | 339.558494 | -0.0218 | -6.41e-05 | -0.0058 |
| p1_h1 | warm_up | T copper_corner | K | 270 | 337.570401 | 337.605868 | -0.0355 | -1.05e-04 | -0.0011 |
| p1_h1 | warm_up | T steel_corner | K | 270 | 334.545231 | 334.488834 | 0.0564 | 1.69e-04 | -0.0081 |
| p1_h1 | warm_up | T plate_middle | K | 270 | 309.022557 | 309.021506 | 0.00105 | 3.40e-06 | 0.00038 |
| p1_h1 | warm_up | T copper_centre | K | 300 | 341.676693 | 341.698639 | -0.0219 | -6.42e-05 | -0.0058 |
| p1_h1 | warm_up | T copper_corner | K | 300 | 339.698524 | 339.734266 | -0.0357 | -1.05e-04 | -0.001 |
| p1_h1 | warm_up | T steel_corner | K | 300 | 336.651844 | 336.595097 | 0.0567 | 1.69e-04 | -0.008 |
| p1_h1 | warm_up | T plate_middle | K | 300 | 310.332656 | 310.331744 | 0.000911 | 2.94e-06 | 0.00042 |
| p1_h2 | steady | T max | K |  | 360.631158 | 360.697845 | -0.0667 | -1.85e-04 | -0.0065 |
| p1_h2 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p1_h2 | steady | heat flow cold | W |  | 15.5814116 | 15.5808549 | 0.000557 | 3.57e-05 | 7e-05 |
| p1_h2 | steady | heat flow top | W |  | 4.41858839 | 4.4191451 | -0.000557 | -1.26e-04 | -7e-05 |
| p1_h2 | steady | heat flow joint from copper into steel | W |  | 19.3338645 | 19.3331401 | 0.000724 | 3.75e-05 | 6.7e-05 |
| p1_h2 | steady | heat flow joint from steel into copper | W |  | -19.3338645 | -19.3331401 | -0.000724 | -3.75e-05 | -6.7e-05 |
| p1_h2 | warm_up | heat flow cold | W | 299.5 | 8.86848853 | 8.86730792 | 0.00118 | 1.33e-04 | 0.00021 |
| p1_h2 | warm_up | heat flow top | W | 299.5 | 2.90563177 | 2.90587118 | -0.000239 | -8.24e-05 | -3e-05 |
| p1_h2 | warm_up | heat flow joint from copper into steel | W | 299.5 | 18.5856737 | 18.5848285 | 0.000845 | 4.55e-05 | 0.0001 |
| p1_h2 | warm_up | heat flow joint from steel into copper | W | 299.5 | -18.5856737 | -18.5848285 | -0.000845 | -4.55e-05 | -0.0001 |
| p1_h2 | steady | heat flow cold + top | W |  | 20 | 20 | 2.42e-11 | 1.21e-12 |  |
| p1_h2 | steady | T copper_centre | K |  | 359.988823 | 360.06083 | -0.072 | -2.00e-04 | -0.0066 |
| p1_h2 | steady | T copper_corner | K |  | 357.912518 | 357.996107 | -0.0836 | -2.33e-04 | -0.0015 |
| p1_h2 | steady | T steel_corner | K |  | 355.037192 | 354.667843 | 0.369 | 1.04e-03 | -0.0088 |
| p1_h2 | steady | T plate_middle | K |  | 321.593026 | 321.589892 | 0.00313 | 9.75e-06 | 0.00019 |
| p1_h2 | warm_up | T copper_centre | K | 30 | 307.951528 | 307.996646 | -0.0451 | -1.46e-04 | -0.0033 |
| p1_h2 | warm_up | T copper_corner | K | 30 | 306.33166 | 306.386567 | -0.0549 | -1.79e-04 | 0.00032 |
| p1_h2 | warm_up | T steel_corner | K | 30 | 304.212022 | 303.912304 | 0.3 | 9.86e-04 | -0.0061 |
| p1_h2 | warm_up | T plate_middle | K | 30 | 293.623343 | 293.621272 | 0.00207 | 7.05e-06 | 0.00016 |
| p1_h2 | warm_up | T copper_centre | K | 60 | 314.766258 | 314.820449 | -0.0542 | -1.72e-04 | -0.0044 |
| p1_h2 | warm_up | T copper_corner | K | 60 | 312.988578 | 313.052898 | -0.0643 | -2.05e-04 | -0.00027 |
| p1_h2 | warm_up | T steel_corner | K | 60 | 310.609754 | 310.285057 | 0.325 | 1.05e-03 | -0.0069 |
| p1_h2 | warm_up | T plate_middle | K | 60 | 295.415372 | 295.410013 | 0.00536 | 1.81e-05 | 0.00041 |
| p1_h2 | warm_up | T copper_centre | K | 90 | 319.932666 | 319.990609 | -0.0579 | -1.81e-04 | -0.0047 |
| p1_h2 | warm_up | T copper_corner | K | 90 | 318.094919 | 318.163194 | -0.0683 | -2.15e-04 | -0.00039 |
| p1_h2 | warm_up | T steel_corner | K | 90 | 315.616243 | 315.28237 | 0.334 | 1.06e-03 | -0.0072 |
| p1_h2 | warm_up | T plate_middle | K | 90 | 297.673795 | 297.666646 | 0.00715 | 2.40e-05 | 0.00043 |
| p1_h2 | warm_up | T copper_centre | K | 120 | 324.284407 | 324.344539 | -0.0601 | -1.85e-04 | -0.005 |
| p1_h2 | warm_up | T copper_corner | K | 120 | 322.411698 | 322.482312 | -0.0706 | -2.19e-04 | -0.00052 |
| p1_h2 | warm_up | T steel_corner | K | 120 | 319.874841 | 319.535735 | 0.339 | 1.06e-03 | -0.0074 |
| p1_h2 | warm_up | T plate_middle | K | 120 | 299.969017 | 299.961135 | 0.00788 | 2.63e-05 | 0.00046 |
| p1_h2 | warm_up | T copper_centre | K | 150 | 328.080321 | 328.141803 | -0.0615 | -1.87e-04 | -0.0051 |
| p1_h2 | warm_up | T copper_corner | K | 150 | 326.182416 | 326.25451 | -0.0721 | -2.21e-04 | -0.00055 |
| p1_h2 | warm_up | T steel_corner | K | 150 | 323.603648 | 323.260632 | 0.343 | 1.06e-03 | -0.0074 |
| p1_h2 | warm_up | T plate_middle | K | 150 | 302.140129 | 302.132288 | 0.00784 | 2.60e-05 | 0.00046 |
| p1_h2 | warm_up | T copper_centre | K | 180 | 331.439201 | 331.501987 | -0.0628 | -1.89e-04 | -0.0053 |
| p1_h2 | warm_up | T copper_corner | K | 180 | 329.521056 | 329.594558 | -0.0735 | -2.23e-04 | -0.0007 |
| p1_h2 | warm_up | T steel_corner | K | 180 | 326.908632 | 326.562708 | 0.346 | 1.06e-03 | -0.0076 |
| p1_h2 | warm_up | T plate_middle | K | 180 | 304.133699 | 304.126179 | 0.00752 | 2.47e-05 | 0.0005 |
| p1_h2 | warm_up | T copper_centre | K | 210 | 334.430579 | 334.494458 | -0.0639 | -1.91e-04 | -0.0057 |
| p1_h2 | warm_up | T copper_corner | K | 210 | 332.495249 | 332.569939 | -0.0747 | -2.25e-04 | -0.0011 |
| p1_h2 | warm_up | T steel_corner | K | 210 | 329.854256 | 329.505874 | 0.348 | 1.06e-03 | -0.008 |
| p1_h2 | warm_up | T plate_middle | K | 210 | 305.940071 | 305.933066 | 0.00701 | 2.29e-05 | 0.00042 |
| p1_h2 | warm_up | T copper_centre | K | 240 | 337.102659 | 337.167356 | -0.0647 | -1.92e-04 | -0.0056 |
| p1_h2 | warm_up | T copper_corner | K | 240 | 335.152331 | 335.227924 | -0.0756 | -2.25e-04 | -0.00093 |
| p1_h2 | warm_up | T steel_corner | K | 240 | 332.486408 | 332.135754 | 0.351 | 1.06e-03 | -0.0079 |
| p1_h2 | warm_up | T plate_middle | K | 240 | 307.566806 | 307.560267 | 0.00654 | 2.13e-05 | 0.00045 |
| p1_h2 | warm_up | T copper_centre | K | 270 | 339.492893 | 339.558494 | -0.0656 | -1.93e-04 | -0.0058 |
| p1_h2 | warm_up | T copper_corner | K | 270 | 337.529299 | 337.605868 | -0.0766 | -2.27e-04 | -0.0011 |
| p1_h2 | warm_up | T steel_corner | K | 270 | 334.841322 | 334.488834 | 0.352 | 1.05e-03 | -0.0081 |
| p1_h2 | warm_up | T plate_middle | K | 270 | 309.02756 | 309.021506 | 0.00605 | 1.96e-05 | 0.00038 |
| p1_h2 | warm_up | T copper_centre | K | 300 | 341.632437 | 341.698639 | -0.0662 | -1.94e-04 | -0.0058 |
| p1_h2 | warm_up | T copper_corner | K | 300 | 339.657031 | 339.734266 | -0.0772 | -2.27e-04 | -0.001 |
| p1_h2 | warm_up | T steel_corner | K | 300 | 336.949419 | 336.595097 | 0.354 | 1.05e-03 | -0.008 |
| p1_h2 | warm_up | T plate_middle | K | 300 | 310.337492 | 310.331744 | 0.00575 | 1.85e-05 | 0.00042 |
| p1_h4 | steady | T max | K |  | 360.562933 | 360.697845 | -0.135 | -3.74e-04 | -0.0065 |
| p1_h4 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p1_h4 | steady | heat flow cold | W |  | 15.5818047 | 15.5808549 | 0.00095 | 6.10e-05 | 7e-05 |
| p1_h4 | steady | heat flow top | W |  | 4.4181953 | 4.4191451 | -0.00095 | -2.15e-04 | -7e-05 |
| p1_h4 | steady | heat flow joint from copper into steel | W |  | 19.3347109 | 19.3331401 | 0.00157 | 8.12e-05 | 6.7e-05 |
| p1_h4 | steady | heat flow joint from steel into copper | W |  | -19.3347109 | -19.3331401 | -0.00157 | -8.12e-05 | -6.7e-05 |
| p1_h4 | warm_up | heat flow cold | W | 299.5 | 8.87025289 | 8.86730792 | 0.00294 | 3.32e-04 | 0.00021 |
| p1_h4 | warm_up | heat flow top | W | 299.5 | 2.90578711 | 2.90587118 | -8.41e-05 | -2.89e-05 | -3e-05 |
| p1_h4 | warm_up | heat flow joint from copper into steel | W | 299.5 | 18.5866965 | 18.5848285 | 0.00187 | 1.01e-04 | 0.0001 |
| p1_h4 | warm_up | heat flow joint from steel into copper | W | 299.5 | -18.5866965 | -18.5848285 | -0.00187 | -1.01e-04 | -0.0001 |
| p1_h4 | steady | heat flow cold + top | W |  | 20 | 20 | 9.26e-12 | 4.63e-13 |  |
| p1_h4 | steady | T copper_centre | K |  | 359.919996 | 360.06083 | -0.141 | -3.91e-04 | -0.0066 |
| p1_h4 | steady | T copper_corner | K |  | 357.794461 | 357.996107 | -0.202 | -5.63e-04 | -0.0015 |
| p1_h4 | steady | T steel_corner | K |  | 355.31119 | 354.667843 | 0.643 | 1.81e-03 | -0.0088 |
| p1_h4 | steady | T plate_middle | K |  | 321.593216 | 321.589892 | 0.00332 | 1.03e-05 | 0.00019 |
| p1_h4 | warm_up | T copper_centre | K | 30 | 307.91053 | 307.996646 | -0.0861 | -2.80e-04 | -0.0033 |
| p1_h4 | warm_up | T copper_corner | K | 30 | 306.251513 | 306.386567 | -0.135 | -4.41e-04 | 0.00032 |
| p1_h4 | warm_up | T steel_corner | K | 30 | 304.459917 | 303.912304 | 0.548 | 1.80e-03 | -0.0061 |
| p1_h4 | warm_up | T plate_middle | K | 30 | 293.621419 | 293.621272 | 0.000148 | 5.03e-07 | 0.00016 |
| p1_h4 | warm_up | T copper_centre | K | 60 | 314.714002 | 314.820449 | -0.106 | -3.38e-04 | -0.0044 |
| p1_h4 | warm_up | T copper_corner | K | 60 | 312.894482 | 313.052898 | -0.158 | -5.06e-04 | -0.00027 |
| p1_h4 | warm_up | T steel_corner | K | 60 | 310.867488 | 310.285057 | 0.582 | 1.88e-03 | -0.0069 |
| p1_h4 | warm_up | T plate_middle | K | 60 | 295.416273 | 295.410013 | 0.00626 | 2.12e-05 | 0.00041 |
| p1_h4 | warm_up | T copper_centre | K | 90 | 319.876291 | 319.990609 | -0.114 | -3.57e-04 | -0.0047 |
| p1_h4 | warm_up | T copper_corner | K | 90 | 317.995449 | 318.163194 | -0.168 | -5.27e-04 | -0.00039 |
| p1_h4 | warm_up | T steel_corner | K | 90 | 315.877159 | 315.28237 | 0.595 | 1.89e-03 | -0.0072 |
| p1_h4 | warm_up | T plate_middle | K | 90 | 297.677131 | 297.666646 | 0.0105 | 3.52e-05 | 0.00043 |
| p1_h4 | warm_up | T copper_centre | K | 120 | 324.226125 | 324.344539 | -0.118 | -3.65e-04 | -0.005 |
| p1_h4 | warm_up | T copper_corner | K | 120 | 322.309492 | 322.482312 | -0.173 | -5.36e-04 | -0.00052 |
| p1_h4 | warm_up | T steel_corner | K | 120 | 320.137819 | 319.535735 | 0.602 | 1.88e-03 | -0.0074 |
| p1_h4 | warm_up | T plate_middle | K | 120 | 299.973723 | 299.961135 | 0.0126 | 4.20e-05 | 0.00046 |
| p1_h4 | warm_up | T copper_centre | K | 150 | 328.020958 | 328.141803 | -0.121 | -3.68e-04 | -0.0051 |
| p1_h4 | warm_up | T copper_corner | K | 150 | 326.078498 | 326.25451 | -0.176 | -5.39e-04 | -0.00055 |
| p1_h4 | warm_up | T steel_corner | K | 150 | 323.868302 | 323.260632 | 0.608 | 1.88e-03 | -0.0074 |
| p1_h4 | warm_up | T plate_middle | K | 150 | 302.145447 | 302.132288 | 0.0132 | 4.36e-05 | 0.00046 |
| p1_h4 | warm_up | T copper_centre | K | 180 | 331.379118 | 331.501987 | -0.123 | -3.71e-04 | -0.0053 |
| p1_h4 | warm_up | T copper_corner | K | 180 | 329.415897 | 329.594558 | -0.179 | -5.42e-04 | -0.0007 |
| p1_h4 | warm_up | T steel_corner | K | 180 | 327.174735 | 326.562708 | 0.612 | 1.87e-03 | -0.0076 |
| p1_h4 | warm_up | T plate_middle | K | 180 | 304.13919 | 304.126179 | 0.013 | 4.28e-05 | 0.0005 |
| p1_h4 | warm_up | T copper_centre | K | 210 | 334.369944 | 334.494458 | -0.125 | -3.72e-04 | -0.0057 |
| p1_h4 | warm_up | T copper_corner | K | 210 | 332.389091 | 332.569939 | -0.181 | -5.44e-04 | -0.0011 |
| p1_h4 | warm_up | T steel_corner | K | 210 | 330.12163 | 329.505874 | 0.616 | 1.87e-03 | -0.008 |
| p1_h4 | warm_up | T plate_middle | K | 210 | 305.9455 | 305.933066 | 0.0124 | 4.06e-05 | 0.00042 |
| p1_h4 | warm_up | T copper_centre | K | 240 | 337.041552 | 337.167356 | -0.126 | -3.73e-04 | -0.0056 |
| p1_h4 | warm_up | T copper_corner | K | 240 | 335.045307 | 335.227924 | -0.183 | -5.45e-04 | -0.00093 |
| p1_h4 | warm_up | T steel_corner | K | 240 | 332.754889 | 332.135754 | 0.619 | 1.86e-03 | -0.0079 |
| p1_h4 | warm_up | T plate_middle | K | 240 | 307.572054 | 307.560267 | 0.0118 | 3.83e-05 | 0.00045 |
| p1_h4 | warm_up | T copper_centre | K | 270 | 339.431353 | 339.558494 | -0.127 | -3.74e-04 | -0.0058 |
| p1_h4 | warm_up | T copper_corner | K | 270 | 337.421492 | 337.605868 | -0.184 | -5.46e-04 | -0.0011 |
| p1_h4 | warm_up | T steel_corner | K | 270 | 335.110762 | 334.488834 | 0.622 | 1.86e-03 | -0.0081 |
| p1_h4 | warm_up | T plate_middle | K | 270 | 309.032571 | 309.021506 | 0.0111 | 3.58e-05 | 0.00038 |
| p1_h4 | warm_up | T copper_centre | K | 300 | 341.570484 | 341.698639 | -0.128 | -3.75e-04 | -0.0058 |
| p1_h4 | warm_up | T copper_corner | K | 300 | 339.548499 | 339.734266 | -0.186 | -5.47e-04 | -0.001 |
| p1_h4 | warm_up | T steel_corner | K | 300 | 337.219685 | 336.595097 | 0.625 | 1.86e-03 | -0.008 |
| p1_h4 | warm_up | T plate_middle | K | 300 | 310.342243 | 310.331744 | 0.0105 | 3.38e-05 | 0.00042 |
| p2_h2 | steady | T max | K |  | 360.694444 | 360.697845 | -0.0034 | -9.43e-06 | -0.0065 |
| p2_h2 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p2_h2 | steady | heat flow cold | W |  | 15.5808977 | 15.5808549 | 4.28e-05 | 2.75e-06 | 7e-05 |
| p2_h2 | steady | heat flow top | W |  | 4.41910228 | 4.4191451 | -4.28e-05 | -9.69e-06 | -7e-05 |
| p2_h2 | steady | heat flow joint from copper into steel | W |  | 19.3331743 | 19.3331401 | 3.43e-05 | 1.77e-06 | 6.7e-05 |
| p2_h2 | steady | heat flow joint from steel into copper | W |  | -19.3331743 | -19.3331401 | -3.43e-05 | -1.77e-06 | -6.7e-05 |
| p2_h2 | warm_up | heat flow cold | W | 299.5 | 8.86684009 | 8.86730792 | -0.000468 | -5.28e-05 | 0.00021 |
| p2_h2 | warm_up | heat flow top | W | 299.5 | 2.90570547 | 2.90587118 | -0.000166 | -5.70e-05 | -3e-05 |
| p2_h2 | warm_up | heat flow joint from copper into steel | W | 299.5 | 18.5847898 | 18.5848285 | -3.87e-05 | -2.08e-06 | 0.0001 |
| p2_h2 | warm_up | heat flow joint from steel into copper | W | 299.5 | -18.5847898 | -18.5848285 | 3.87e-05 | 2.08e-06 | -0.0001 |
| p2_h2 | steady | heat flow cold + top | W |  | 20 | 20 | 3.31e-11 | 1.65e-12 |  |
| p2_h2 | steady | T copper_centre | K |  | 360.057389 | 360.06083 | -0.00344 | -9.56e-06 | -0.0066 |
| p2_h2 | steady | T copper_corner | K |  | 357.987622 | 357.996107 | -0.00848 | -2.37e-05 | -0.0015 |
| p2_h2 | steady | T steel_corner | K |  | 354.688708 | 354.667843 | 0.0209 | 5.88e-05 | -0.0088 |
| p2_h2 | steady | T plate_middle | K |  | 321.589983 | 321.589892 | 9.17e-05 | 2.85e-07 | 0.00019 |
| p2_h2 | warm_up | T copper_centre | K | 30 | 307.991519 | 307.996646 | -0.00513 | -1.66e-05 | -0.0033 |
| p2_h2 | warm_up | T copper_corner | K | 30 | 306.377884 | 306.386567 | -0.00868 | -2.83e-05 | 0.00032 |
| p2_h2 | warm_up | T steel_corner | K | 30 | 303.926179 | 303.912304 | 0.0139 | 4.57e-05 | -0.0061 |
| p2_h2 | warm_up | T plate_middle | K | 30 | 293.622281 | 293.621272 | 0.00101 | 3.44e-06 | 0.00016 |
| p2_h2 | warm_up | T copper_centre | K | 60 | 314.816292 | 314.820449 | -0.00416 | -1.32e-05 | -0.0044 |
| p2_h2 | warm_up | T copper_corner | K | 60 | 313.044596 | 313.052898 | -0.0083 | -2.65e-05 | -0.00027 |
| p2_h2 | warm_up | T steel_corner | K | 60 | 310.301608 | 310.285057 | 0.0166 | 5.33e-05 | -0.0069 |
| p2_h2 | warm_up | T plate_middle | K | 60 | 295.410949 | 295.410013 | 0.000935 | 3.17e-06 | 0.00041 |
| p2_h2 | warm_up | T copper_centre | K | 90 | 319.986722 | 319.990609 | -0.00389 | -1.21e-05 | -0.0047 |
| p2_h2 | warm_up | T copper_corner | K | 90 | 318.154945 | 318.163194 | -0.00825 | -2.59e-05 | -0.00039 |
| p2_h2 | warm_up | T steel_corner | K | 90 | 315.299843 | 315.28237 | 0.0175 | 5.54e-05 | -0.0072 |
| p2_h2 | warm_up | T plate_middle | K | 90 | 297.667514 | 297.666646 | 0.000867 | 2.91e-06 | 0.00043 |
| p2_h2 | warm_up | T copper_centre | K | 120 | 324.340584 | 324.344539 | -0.00395 | -1.22e-05 | -0.005 |
| p2_h2 | warm_up | T copper_corner | K | 120 | 322.473886 | 322.482312 | -0.00843 | -2.61e-05 | -0.00052 |
| p2_h2 | warm_up | T steel_corner | K | 120 | 319.553553 | 319.535735 | 0.0178 | 5.58e-05 | -0.0074 |
| p2_h2 | warm_up | T plate_middle | K | 120 | 299.96189 | 299.961135 | 0.000755 | 2.52e-06 | 0.00046 |
| p2_h2 | warm_up | T copper_centre | K | 150 | 328.137877 | 328.141803 | -0.00393 | -1.20e-05 | -0.0051 |
| p2_h2 | warm_up | T copper_corner | K | 150 | 326.24603 | 326.25451 | -0.00848 | -2.60e-05 | -0.00055 |
| p2_h2 | warm_up | T steel_corner | K | 150 | 323.278763 | 323.260632 | 0.0181 | 5.61e-05 | -0.0074 |
| p2_h2 | warm_up | T plate_middle | K | 150 | 302.132721 | 302.132288 | 0.000432 | 1.43e-06 | 0.00046 |
| p2_h2 | warm_up | T copper_centre | K | 180 | 331.497787 | 331.501987 | -0.0042 | -1.27e-05 | -0.0053 |
| p2_h2 | warm_up | T copper_corner | K | 180 | 329.585747 | 329.594558 | -0.00881 | -2.67e-05 | -0.0007 |
| p2_h2 | warm_up | T steel_corner | K | 180 | 326.580817 | 326.562708 | 0.0181 | 5.55e-05 | -0.0076 |
| p2_h2 | warm_up | T plate_middle | K | 180 | 304.126303 | 304.126179 | 0.000123 | 4.05e-07 | 0.0005 |
| p2_h2 | warm_up | T copper_centre | K | 210 | 334.490008 | 334.494458 | -0.00445 | -1.33e-05 | -0.0057 |
| p2_h2 | warm_up | T copper_corner | K | 210 | 332.560828 | 332.569939 | -0.00911 | -2.74e-05 | -0.0011 |
| p2_h2 | warm_up | T steel_corner | K | 210 | 329.523942 | 329.505874 | 0.0181 | 5.48e-05 | -0.008 |
| p2_h2 | warm_up | T plate_middle | K | 210 | 305.932829 | 305.933066 | -0.000236 | -7.73e-07 | 0.00042 |
| p2_h2 | warm_up | T copper_centre | K | 240 | 337.162822 | 337.167356 | -0.00453 | -1.34e-05 | -0.0056 |
| p2_h2 | warm_up | T copper_corner | K | 240 | 335.218685 | 335.227924 | -0.00924 | -2.76e-05 | -0.00093 |
| p2_h2 | warm_up | T steel_corner | K | 240 | 332.153918 | 332.135754 | 0.0182 | 5.47e-05 | -0.0079 |
| p2_h2 | warm_up | T plate_middle | K | 240 | 307.559782 | 307.560267 | -0.000486 | -1.58e-06 | 0.00045 |
| p2_h2 | warm_up | T copper_centre | K | 270 | 339.553715 | 339.558494 | -0.00478 | -1.41e-05 | -0.0058 |
| p2_h2 | warm_up | T copper_corner | K | 270 | 337.596349 | 337.605868 | -0.00952 | -2.82e-05 | -0.0011 |
| p2_h2 | warm_up | T steel_corner | K | 270 | 334.506922 | 334.488834 | 0.0181 | 5.41e-05 | -0.0081 |
| p2_h2 | warm_up | T plate_middle | K | 270 | 309.020778 | 309.021506 | -0.000728 | -2.36e-06 | 0.00038 |
| p2_h2 | warm_up | T copper_centre | K | 300 | 341.693863 | 341.698639 | -0.00478 | -1.40e-05 | -0.0058 |
| p2_h2 | warm_up | T copper_corner | K | 300 | 339.724718 | 339.734266 | -0.00955 | -2.81e-05 | -0.001 |
| p2_h2 | warm_up | T steel_corner | K | 300 | 336.613337 | 336.595097 | 0.0182 | 5.42e-05 | -0.008 |
| p2_h2 | warm_up | T plate_middle | K | 300 | 310.330956 | 310.331744 | -0.000788 | -2.54e-06 | 0.00042 |
| p2_h4_dt05 | steady | T max | K |  | 360.684927 | 360.697845 | -0.0129 | -3.58e-05 | -0.0065 |
| p2_h4_dt05 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p2_h4_dt05 | steady | heat flow cold | W |  | 15.5810041 | 15.5808549 | 0.000149 | 9.58e-06 | 7e-05 |
| p2_h4_dt05 | steady | heat flow top | W |  | 4.41899588 | 4.4191451 | -0.000149 | -3.38e-05 | -7e-05 |
| p2_h4_dt05 | steady | heat flow joint from copper into steel | W |  | 19.3332717 | 19.3331401 | 0.000132 | 6.81e-06 | 6.7e-05 |
| p2_h4_dt05 | steady | heat flow joint from steel into copper | W |  | -19.3332717 | -19.3331401 | -0.000132 | -6.81e-06 | -6.7e-05 |
| p2_h4_dt05 | warm_up | heat flow cold | W | 299.75 | 8.873325 | 8.87346211 | -0.000137 | -1.55e-05 | 0.00021 |
| p2_h4_dt05 | warm_up | heat flow top | W | 299.75 | 2.90704691 | 2.90725966 | -0.000213 | -7.32e-05 | -3.1e-05 |
| p2_h4_dt05 | warm_up | heat flow joint from copper into steel | W | 299.75 | 18.5856206 | 18.5855162 | 0.000104 | 5.62e-06 | 9.8e-05 |
| p2_h4_dt05 | warm_up | heat flow joint from steel into copper | W | 299.75 | -18.5856206 | -18.5855162 | -0.000104 | -5.62e-06 | -9.8e-05 |
| p2_h4_dt05 | steady | heat flow cold + top | W |  | 20 | 20 | -2.61e-12 | -1.31e-13 |  |
| p2_h4_dt05 | steady | T copper_centre | K |  | 360.047876 | 360.06083 | -0.013 | -3.60e-05 | -0.0066 |
| p2_h4_dt05 | steady | T copper_corner | K |  | 357.995167 | 357.996107 | -0.00094 | -2.62e-06 | -0.0015 |
| p2_h4_dt05 | steady | T steel_corner | K |  | 354.871404 | 354.667843 | 0.204 | 5.74e-04 | -0.0088 |
| p2_h4_dt05 | steady | T plate_middle | K |  | 321.589733 | 321.589892 | -0.000159 | -4.93e-07 | 0.00019 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 30 | 307.988082 | 307.996646 | -0.00856 | -2.78e-05 | -0.0033 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 30 | 306.386664 | 306.386567 | 9.69e-05 | 3.16e-07 | 0.00032 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 30 | 304.068718 | 303.912304 | 0.156 | 5.15e-04 | -0.0061 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 30 | 293.621584 | 293.621272 | 0.000312 | 1.06e-06 | 0.00016 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 60 | 314.810322 | 314.820449 | -0.0101 | -3.22e-05 | -0.0044 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 60 | 313.052596 | 313.052898 | -0.000302 | -9.64e-07 | -0.00027 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 60 | 310.457788 | 310.285057 | 0.173 | 5.57e-04 | -0.0069 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 60 | 295.410897 | 295.410013 | 0.000884 | 2.99e-06 | 0.00041 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 90 | 319.979938 | 319.990609 | -0.0107 | -3.33e-05 | -0.0047 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 90 | 318.162769 | 318.163194 | -0.000424 | -1.33e-06 | -0.00039 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 90 | 315.461362 | 315.28237 | 0.179 | 5.68e-04 | -0.0072 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 90 | 297.66773 | 297.666646 | 0.00108 | 3.64e-06 | 0.00043 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 120 | 324.333375 | 324.344539 | -0.0112 | -3.44e-05 | -0.005 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 120 | 322.481648 | 322.482312 | -0.000664 | -2.06e-06 | -0.00052 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 120 | 319.718197 | 319.535735 | 0.182 | 5.71e-04 | -0.0074 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 120 | 299.962187 | 299.961135 | 0.00105 | 3.51e-06 | 0.00046 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 150 | 328.130382 | 328.141803 | -0.0114 | -3.48e-05 | -0.0051 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 150 | 326.253767 | 326.25451 | -0.000743 | -2.28e-06 | -0.00055 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 150 | 323.44566 | 323.260632 | 0.185 | 5.72e-04 | -0.0074 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 150 | 302.13302 | 302.132288 | 0.000731 | 2.42e-06 | 0.00046 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 180 | 331.490071 | 331.501987 | -0.0119 | -3.59e-05 | -0.0053 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 180 | 329.59347 | 329.594558 | -0.00109 | -3.30e-06 | -0.0007 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 180 | 326.749522 | 326.562708 | 0.187 | 5.72e-04 | -0.0076 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 180 | 304.126574 | 304.126179 | 0.000394 | 1.30e-06 | 0.0005 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 210 | 334.482107 | 334.494458 | -0.0124 | -3.69e-05 | -0.0057 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 210 | 332.568542 | 332.569939 | -0.0014 | -4.20e-06 | -0.0011 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 210 | 329.694181 | 329.505874 | 0.188 | 5.71e-04 | -0.008 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 210 | 305.933062 | 305.933066 | -3.19e-06 | -1.04e-08 | 0.00042 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 240 | 337.154759 | 337.167356 | -0.0126 | -3.74e-05 | -0.0056 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 240 | 335.226391 | 335.227924 | -0.00153 | -4.57e-06 | -0.00093 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 240 | 332.325493 | 332.135754 | 0.19 | 5.71e-04 | -0.0079 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 240 | 307.559975 | 307.560267 | -0.000292 | -9.50e-07 | 0.00045 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 270 | 339.54551 | 339.558494 | -0.013 | -3.82e-05 | -0.0058 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 270 | 337.604048 | 337.605868 | -0.00182 | -5.39e-06 | -0.0011 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 270 | 334.679679 | 334.488834 | 0.191 | 5.71e-04 | -0.0081 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 270 | 309.020933 | 309.021506 | -0.000573 | -1.85e-06 | 0.00038 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 300 | 341.68553 | 341.698639 | -0.0131 | -3.84e-05 | -0.0058 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 300 | 339.732409 | 339.734266 | -0.00186 | -5.47e-06 | -0.001 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 300 | 336.787144 | 336.595097 | 0.192 | 5.71e-04 | -0.008 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 300 | 310.331075 | 310.331744 | -0.00067 | -2.16e-06 | 0.00042 |
