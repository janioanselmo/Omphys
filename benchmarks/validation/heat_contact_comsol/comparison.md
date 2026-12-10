<!-- Written by compare.py; do not edit by hand. -->

| run | degree | cells | unknowns | time_steps | elapsed_s |
| --- | --- | --- | --- | --- | --- |
| heat_contact_comsol | P2 | 4158 | 15660 | 300 | 7.6 |
| p1_h1 | P1 | 231905 | 90820 | 300 | 74.2 |
| p1_h2 | P1 | 30740 | 14152 | 300 | 11.6 |
| p1_h4 | P1 | 4158 | 2580 | 300 | 3.9 |
| p2_h2 | P2 | 30740 | 97992 | 300 | 48.2 |
| p2_h4_dt05 | P2 | 4158 | 15660 | 600 | 15.8 |

Stationary diagonal (0, 0, 5 mm) to (40, 40, 5 mm), Omphys - COMSOL Extremely fine at COMSOL's points, the point on the contact edge left out:

| run | points | max_abs_difference_K | x_at_max_m | rms_difference_K | comsol_spread_max_abs_K | comsol_spread_rms_K |
| --- | --- | --- | --- | --- | --- | --- |
| heat_contact_comsol | 80 | 0.054 | 0.0205 | 0.0087 | 0.0225 | 0.00316 |
| p1_h1 | 80 | 0.0394 | 0.0205 | 0.00829 | 0.0225 | 0.00316 |
| p1_h2 | 80 | 0.105 | 0.0205 | 0.033 | 0.0225 | 0.00316 |
| p1_h4 | 80 | 0.26 | 0.0215 | 0.0848 | 0.0225 | 0.00316 |
| p2_h2 | 80 | 0.028 | 0.0205 | 0.00322 | 0.0225 | 0.00316 |
| p2_h4_dt05 | 80 | 0.054 | 0.0205 | 0.0087 | 0.0225 | 0.00316 |

| run | study | quantity | unit | time_s | omphys | comsol | difference | relative_error | comsol_spread |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| heat_contact_comsol | steady | T max | K |  | 370.38341 | 370.385206 | -0.0018 | -4.85e-06 | -0.00081 |
| heat_contact_comsol | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| heat_contact_comsol | steady | heat flow cold | W |  | 15.4908568 | 15.4908232 | 3.36e-05 | 2.17e-06 | 1.8e-05 |
| heat_contact_comsol | steady | heat flow top | W |  | 4.50914321 | 4.50917677 | -3.36e-05 | -7.44e-06 | -1.8e-05 |
| heat_contact_comsol | steady | heat flow joint from copper into steel | W |  | 19.2360649 | 19.2360466 | 1.83e-05 | 9.50e-07 | 8.2e-06 |
| heat_contact_comsol | steady | heat flow joint from copper into steel (COMSOL: h_c times the jump) | W |  | 19.2360649 | 19.2360466 | 1.83e-05 | 9.50e-07 | 8.2e-06 |
| heat_contact_comsol | steady | heat flow joint from steel into copper | W |  | -19.2360649 | -19.2360466 | -1.83e-05 | -9.50e-07 | -8.2e-06 |
| heat_contact_comsol | warm_up | heat flow cold | W | 299.5 | 8.62440136 | 8.62489606 | -0.000495 | -5.74e-05 | -0.0001 |
| heat_contact_comsol | warm_up | heat flow top | W | 299.5 | 2.95008 | 2.95023775 | -0.000158 | -5.35e-05 | -4.1e-05 |
| heat_contact_comsol | warm_up | heat flow joint from copper into steel | W | 299.5 | 18.4541876 | 18.4542675 | -7.99e-05 | -4.33e-06 | -1.5e-05 |
| heat_contact_comsol | warm_up | heat flow joint from copper into steel (COMSOL: h_c times the jump) | W | 299.5 | 18.4541876 | 18.4542621 | -7.45e-05 | -4.04e-06 | -1.4e-05 |
| heat_contact_comsol | warm_up | heat flow joint from steel into copper | W | 299.5 | -18.4541876 | -18.4542675 | 7.99e-05 | 4.33e-06 | 1.5e-05 |
| heat_contact_comsol | steady | heat flow cold + top | W |  | 20 | 20 | 1.57e-11 | 7.83e-13 |  |
| heat_contact_comsol | steady | T copper_face - T steel_face | K |  | 11.2013699 | 11.2036272 | -0.00226 | -2.01e-04 | -0.00098 |
| heat_contact_comsol | steady | T copper_centre | K |  | 369.763845 | 369.76562 | -0.00178 | -4.80e-06 | -0.00085 |
| heat_contact_comsol | steady | T copper_corner | K |  | 368.022047 | 368.023995 | -0.00195 | -5.29e-06 | -0.00089 |
| heat_contact_comsol | steady | T steel_corner | K |  | 353.783916 | 353.747769 | 0.0361 | 1.02e-04 | -0.013 |
| heat_contact_comsol | steady | T plate_middle | K |  | 321.424211 | 321.424612 | -0.000401 | -1.25e-06 | 5.4e-05 |
| heat_contact_comsol | steady | T copper_face | K |  | 368.803136 | 368.804509 | -0.00137 | -3.72e-06 | -0.00076 |
| heat_contact_comsol | steady | T steel_face | K |  | 357.601766 | 357.600882 | 0.000884 | 2.47e-06 | 0.00022 |
| heat_contact_comsol | warm_up | T copper_face - T steel_face | K | 30 | 7.65233887 | 7.65533494 | -0.003 | -3.91e-04 | -0.00028 |
| heat_contact_comsol | warm_up | T copper_face - T steel_face | K | 60 | 8.78354335 | 8.78542629 | -0.00188 | -2.14e-04 | -0.00023 |
| heat_contact_comsol | warm_up | T copper_face - T steel_face | K | 90 | 9.27476302 | 9.276515 | -0.00175 | -1.89e-04 | -0.00033 |
| heat_contact_comsol | warm_up | T copper_face - T steel_face | K | 120 | 9.57091248 | 9.57269675 | -0.00178 | -1.86e-04 | -0.00046 |
| heat_contact_comsol | warm_up | T copper_face - T steel_face | K | 150 | 9.7814323 | 9.78329227 | -0.00186 | -1.90e-04 | -0.00052 |
| heat_contact_comsol | warm_up | T copper_face - T steel_face | K | 180 | 9.94688878 | 9.94873797 | -0.00185 | -1.86e-04 | -0.00057 |
| heat_contact_comsol | warm_up | T copper_face - T steel_face | K | 210 | 10.0850506 | 10.0868877 | -0.00184 | -1.82e-04 | -0.0006 |
| heat_contact_comsol | warm_up | T copper_face - T steel_face | K | 240 | 10.2044189 | 10.2062798 | -0.00186 | -1.82e-04 | -0.00064 |
| heat_contact_comsol | warm_up | T copper_face - T steel_face | K | 270 | 10.3094331 | 10.3113444 | -0.00191 | -1.85e-04 | -0.0007 |
| heat_contact_comsol | warm_up | T copper_face - T steel_face | K | 300 | 10.4026805 | 10.4046287 | -0.00195 | -1.87e-04 | -0.00073 |
| heat_contact_comsol | warm_up | T copper_centre | K | 30 | 313.460596 | 313.466506 | -0.00591 | -1.89e-05 | -0.00041 |
| heat_contact_comsol | warm_up | T copper_corner | K | 30 | 312.168891 | 312.174701 | -0.00581 | -1.86e-05 | -0.00047 |
| heat_contact_comsol | warm_up | T steel_corner | K | 30 | 301.837507 | 301.807218 | 0.0303 | 1.00e-04 | -0.0099 |
| heat_contact_comsol | warm_up | T plate_middle | K | 30 | 293.479816 | 293.479317 | 0.000499 | 1.70e-06 | 9.5e-06 |
| heat_contact_comsol | warm_up | T copper_face | K | 30 | 312.811615 | 312.81721 | -0.00559 | -1.79e-05 | -0.0004 |
| heat_contact_comsol | warm_up | T steel_face | K | 30 | 305.159277 | 305.161875 | -0.0026 | -8.51e-06 | -0.00012 |
| heat_contact_comsol | warm_up | T copper_centre | K | 60 | 321.815214 | 321.818951 | -0.00374 | -1.16e-05 | -0.00041 |
| heat_contact_comsol | warm_up | T copper_corner | K | 60 | 320.332359 | 320.336187 | -0.00383 | -1.19e-05 | -0.00047 |
| heat_contact_comsol | warm_up | T steel_corner | K | 60 | 308.370378 | 308.336968 | 0.0334 | 1.08e-04 | -0.011 |
| heat_contact_comsol | warm_up | T plate_middle | K | 60 | 295.043458 | 295.043202 | 0.000256 | 8.68e-07 | 3.4e-06 |
| heat_contact_comsol | warm_up | T copper_face | K | 60 | 321.065783 | 321.069254 | -0.00347 | -1.08e-05 | -0.00039 |
| heat_contact_comsol | warm_up | T steel_face | K | 60 | 312.28224 | 312.283827 | -0.00159 | -5.08e-06 | -0.00015 |
| heat_contact_comsol | warm_up | T copper_centre | K | 90 | 327.573194 | 327.576265 | -0.00307 | -9.38e-06 | -0.00048 |
| heat_contact_comsol | warm_up | T copper_corner | K | 90 | 326.026093 | 326.029308 | -0.00322 | -9.86e-06 | -0.00054 |
| heat_contact_comsol | warm_up | T steel_corner | K | 90 | 313.505188 | 313.470974 | 0.0342 | 1.09e-04 | -0.011 |
| heat_contact_comsol | warm_up | T plate_middle | K | 90 | 297.188961 | 297.188724 | 0.000238 | 8.00e-07 | 2.8e-05 |
| heat_contact_comsol | warm_up | T copper_face | K | 90 | 326.780489 | 326.783285 | -0.0028 | -8.56e-06 | -0.00045 |
| heat_contact_comsol | warm_up | T steel_face | K | 90 | 317.505726 | 317.50677 | -0.00104 | -3.29e-06 | -0.00012 |
| heat_contact_comsol | warm_up | T copper_centre | K | 120 | 332.242056 | 332.244863 | -0.00281 | -8.45e-06 | -0.00067 |
| heat_contact_comsol | warm_up | T copper_corner | K | 120 | 330.662381 | 330.665355 | -0.00297 | -9.00e-06 | -0.00072 |
| heat_contact_comsol | warm_up | T steel_corner | K | 120 | 317.855524 | 317.821044 | 0.0345 | 1.08e-04 | -0.012 |
| heat_contact_comsol | warm_up | T plate_middle | K | 120 | 299.442376 | 299.442216 | 0.00016 | 5.34e-07 | 0.00012 |
| heat_contact_comsol | warm_up | T copper_face | K | 120 | 331.423423 | 331.42594 | -0.00252 | -7.59e-06 | -0.00063 |
| heat_contact_comsol | warm_up | T steel_face | K | 120 | 321.852511 | 321.853244 | -0.000733 | -2.28e-06 | -0.00017 |
| heat_contact_comsol | warm_up | T copper_centre | K | 150 | 336.253814 | 336.2567 | -0.00289 | -8.58e-06 | -0.00067 |
| heat_contact_comsol | warm_up | T copper_corner | K | 150 | 334.652605 | 334.655665 | -0.00306 | -9.14e-06 | -0.00072 |
| heat_contact_comsol | warm_up | T steel_corner | K | 150 | 321.656015 | 321.621568 | 0.0344 | 1.07e-04 | -0.012 |
| heat_contact_comsol | warm_up | T plate_middle | K | 150 | 301.607894 | 301.607889 | 5.06e-06 | 1.68e-08 | 0.00011 |
| heat_contact_comsol | warm_up | T copper_face | K | 150 | 335.416805 | 335.419384 | -0.00258 | -7.69e-06 | -0.00063 |
| heat_contact_comsol | warm_up | T steel_face | K | 150 | 325.635373 | 325.636092 | -0.000719 | -2.21e-06 | -0.00011 |
| heat_contact_comsol | warm_up | T copper_centre | K | 180 | 339.781301 | 339.784054 | -0.00275 | -8.10e-06 | -0.00071 |
| heat_contact_comsol | warm_up | T copper_corner | K | 180 | 338.16357 | 338.166508 | -0.00294 | -8.69e-06 | -0.00076 |
| heat_contact_comsol | warm_up | T steel_corner | K | 180 | 325.021202 | 324.986655 | 0.0345 | 1.06e-04 | -0.012 |
| heat_contact_comsol | warm_up | T plate_middle | K | 180 | 303.613176 | 303.613526 | -0.00035 | -1.15e-06 | 8.9e-05 |
| heat_contact_comsol | warm_up | T copper_face | K | 180 | 338.929867 | 338.932307 | -0.00244 | -7.20e-06 | -0.00066 |
| heat_contact_comsol | warm_up | T steel_face | K | 180 | 328.982978 | 328.983569 | -0.000591 | -1.80e-06 | -8.3e-05 |
| heat_contact_comsol | warm_up | T copper_centre | K | 210 | 342.914357 | 342.916977 | -0.00262 | -7.64e-06 | -0.00059 |
| heat_contact_comsol | warm_up | T copper_corner | K | 210 | 341.282929 | 341.28574 | -0.00281 | -8.24e-06 | -0.00064 |
| heat_contact_comsol | warm_up | T steel_corner | K | 210 | 328.019627 | 327.984951 | 0.0347 | 1.06e-04 | -0.012 |
| heat_contact_comsol | warm_up | T plate_middle | K | 210 | 305.438872 | 305.439505 | -0.000633 | -2.07e-06 | 8.3e-05 |
| heat_contact_comsol | warm_up | T copper_face | K | 210 | 342.050884 | 342.053187 | -0.0023 | -6.73e-06 | -0.00053 |
| heat_contact_comsol | warm_up | T steel_face | K | 210 | 331.965833 | 331.966299 | -0.000466 | -1.40e-06 | 6.4e-05 |
| heat_contact_comsol | warm_up | T copper_centre | K | 240 | 345.710092 | 345.712791 | -0.0027 | -7.81e-06 | -0.00062 |
| heat_contact_comsol | warm_up | T copper_corner | K | 240 | 344.066853 | 344.069743 | -0.00289 | -8.40e-06 | -0.00067 |
| heat_contact_comsol | warm_up | T steel_corner | K | 240 | 330.699253 | 330.664613 | 0.0346 | 1.05e-04 | -0.012 |
| heat_contact_comsol | warm_up | T plate_middle | K | 240 | 307.087715 | 307.088568 | -0.000853 | -2.78e-06 | 8.2e-05 |
| heat_contact_comsol | warm_up | T copper_face | K | 240 | 344.83622 | 344.838594 | -0.00237 | -6.89e-06 | -0.00056 |
| heat_contact_comsol | warm_up | T steel_face | K | 240 | 334.631801 | 334.632314 | -0.000513 | -1.53e-06 | 7.9e-05 |
| heat_contact_comsol | warm_up | T copper_centre | K | 270 | 348.210388 | 348.21347 | -0.00308 | -8.85e-06 | -0.00097 |
| heat_contact_comsol | warm_up | T copper_corner | K | 270 | 346.556764 | 346.560035 | -0.00327 | -9.44e-06 | -0.001 |
| heat_contact_comsol | warm_up | T steel_corner | K | 270 | 333.097452 | 333.063127 | 0.0343 | 1.03e-04 | -0.012 |
| heat_contact_comsol | warm_up | T plate_middle | K | 270 | 308.571028 | 308.572177 | -0.00115 | -3.72e-06 | -7.5e-05 |
| heat_contact_comsol | warm_up | T copper_face | K | 270 | 347.327368 | 347.330116 | -0.00275 | -7.91e-06 | -0.00091 |
| heat_contact_comsol | warm_up | T steel_face | K | 270 | 337.017935 | 337.018772 | -0.000837 | -2.48e-06 | -0.00021 |
| heat_contact_comsol | warm_up | T copper_centre | K | 300 | 350.448886 | 350.452163 | -0.00328 | -9.35e-06 | -0.0011 |
| heat_contact_comsol | warm_up | T copper_corner | K | 300 | 348.786043 | 348.789508 | -0.00346 | -9.93e-06 | -0.0012 |
| heat_contact_comsol | warm_up | T steel_corner | K | 300 | 335.245305 | 335.211122 | 0.0342 | 1.02e-04 | -0.012 |
| heat_contact_comsol | warm_up | T plate_middle | K | 300 | 309.902879 | 309.904213 | -0.00133 | -4.31e-06 | -0.00017 |
| heat_contact_comsol | warm_up | T copper_face | K | 300 | 349.557743 | 349.56068 | -0.00294 | -8.40e-06 | -0.0011 |
| heat_contact_comsol | warm_up | T steel_face | K | 300 | 339.155063 | 339.156051 | -0.000988 | -2.91e-06 | -0.00032 |
| p1_h1 | steady | T max | K |  | 370.376566 | 370.385206 | -0.00864 | -2.33e-05 | -0.00081 |
| p1_h1 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p1_h1 | steady | heat flow cold | W |  | 15.4908745 | 15.4908232 | 5.13e-05 | 3.31e-06 | 1.8e-05 |
| p1_h1 | steady | heat flow top | W |  | 4.50912548 | 4.50917677 | -5.13e-05 | -1.14e-05 | -1.8e-05 |
| p1_h1 | steady | heat flow joint from copper into steel | W |  | 19.2361456 | 19.2360466 | 9.9e-05 | 5.14e-06 | 8.2e-06 |
| p1_h1 | steady | heat flow joint from copper into steel (COMSOL: h_c times the jump) | W |  | 19.2361456 | 19.2360466 | 9.9e-05 | 5.14e-06 | 8.2e-06 |
| p1_h1 | steady | heat flow joint from steel into copper | W |  | -19.2361456 | -19.2360466 | -9.9e-05 | -5.14e-06 | -8.2e-06 |
| p1_h1 | warm_up | heat flow cold | W | 299.5 | 8.62449149 | 8.62489606 | -0.000405 | -4.69e-05 | -0.0001 |
| p1_h1 | warm_up | heat flow top | W | 299.5 | 2.95011894 | 2.95023775 | -0.000119 | -4.03e-05 | -4.1e-05 |
| p1_h1 | warm_up | heat flow joint from copper into steel | W | 299.5 | 18.4542715 | 18.4542675 | 4.05e-06 | 2.20e-07 | -1.5e-05 |
| p1_h1 | warm_up | heat flow joint from copper into steel (COMSOL: h_c times the jump) | W | 299.5 | 18.4542715 | 18.4542621 | 9.43e-06 | 5.11e-07 | -1.4e-05 |
| p1_h1 | warm_up | heat flow joint from steel into copper | W | 299.5 | -18.4542715 | -18.4542675 | -4.05e-06 | -2.20e-07 | 1.5e-05 |
| p1_h1 | steady | heat flow cold + top | W |  | 20 | 20 | -3.3e-11 | -1.65e-12 |  |
| p1_h1 | steady | T copper_face - T steel_face | K |  | 11.1930512 | 11.2036272 | -0.0106 | -9.44e-04 | -0.00098 |
| p1_h1 | steady | T copper_centre | K |  | 369.756403 | 369.76562 | -0.00922 | -2.49e-05 | -0.00085 |
| p1_h1 | steady | T copper_corner | K |  | 368.0132 | 368.023995 | -0.0108 | -2.93e-05 | -0.00089 |
| p1_h1 | steady | T steel_corner | K |  | 353.748245 | 353.747769 | 0.000476 | 1.35e-06 | -0.013 |
| p1_h1 | steady | T plate_middle | K |  | 321.424948 | 321.424612 | 0.000336 | 1.05e-06 | 5.4e-05 |
| p1_h1 | steady | T copper_face | K |  | 368.794759 | 368.804509 | -0.00975 | -2.64e-05 | -0.00076 |
| p1_h1 | steady | T steel_face | K |  | 357.601708 | 357.600882 | 0.000826 | 2.31e-06 | 0.00022 |
| p1_h1 | warm_up | T copper_face - T steel_face | K | 30 | 7.64241201 | 7.65533494 | -0.0129 | -1.69e-03 | -0.00028 |
| p1_h1 | warm_up | T copper_face - T steel_face | K | 60 | 8.77352321 | 8.78542629 | -0.0119 | -1.35e-03 | -0.00023 |
| p1_h1 | warm_up | T copper_face - T steel_face | K | 90 | 9.26490277 | 9.276515 | -0.0116 | -1.25e-03 | -0.00033 |
| p1_h1 | warm_up | T copper_face - T steel_face | K | 120 | 9.56121211 | 9.57269675 | -0.0115 | -1.20e-03 | -0.00046 |
| p1_h1 | warm_up | T copper_face - T steel_face | K | 150 | 9.77187317 | 9.78329227 | -0.0114 | -1.17e-03 | -0.00052 |
| p1_h1 | warm_up | T copper_face - T steel_face | K | 180 | 9.93745613 | 9.94873797 | -0.0113 | -1.13e-03 | -0.00057 |
| p1_h1 | warm_up | T copper_face - T steel_face | K | 210 | 10.0757324 | 10.0868877 | -0.0112 | -1.11e-03 | -0.0006 |
| p1_h1 | warm_up | T copper_face - T steel_face | K | 240 | 10.1952045 | 10.2062798 | -0.0111 | -1.09e-03 | -0.00064 |
| p1_h1 | warm_up | T copper_face - T steel_face | K | 270 | 10.3003123 | 10.3113444 | -0.011 | -1.07e-03 | -0.0007 |
| p1_h1 | warm_up | T copper_face - T steel_face | K | 300 | 10.3936441 | 10.4046287 | -0.011 | -1.06e-03 | -0.00073 |
| p1_h1 | warm_up | T copper_centre | K | 30 | 313.456301 | 313.466506 | -0.0102 | -3.26e-05 | -0.00041 |
| p1_h1 | warm_up | T copper_corner | K | 30 | 312.163376 | 312.174701 | -0.0113 | -3.63e-05 | -0.00047 |
| p1_h1 | warm_up | T steel_corner | K | 30 | 301.809713 | 301.807218 | 0.0025 | 8.27e-06 | -0.0099 |
| p1_h1 | warm_up | T plate_middle | K | 30 | 293.48011 | 293.479317 | 0.000793 | 2.70e-06 | 9.5e-06 |
| p1_h1 | warm_up | T copper_face | K | 30 | 312.806538 | 312.81721 | -0.0107 | -3.41e-05 | -0.0004 |
| p1_h1 | warm_up | T steel_face | K | 30 | 305.164126 | 305.161875 | 0.00225 | 7.38e-06 | -0.00012 |
| p1_h1 | warm_up | T copper_centre | K | 60 | 321.809359 | 321.818951 | -0.00959 | -2.98e-05 | -0.00041 |
| p1_h1 | warm_up | T copper_corner | K | 60 | 320.325241 | 320.336187 | -0.0109 | -3.42e-05 | -0.00047 |
| p1_h1 | warm_up | T steel_corner | K | 60 | 308.339068 | 308.336968 | 0.0021 | 6.81e-06 | -0.011 |
| p1_h1 | warm_up | T plate_middle | K | 60 | 295.044333 | 295.043202 | 0.00113 | 3.83e-06 | 3.4e-06 |
| p1_h1 | warm_up | T copper_face | K | 60 | 321.05908 | 321.069254 | -0.0102 | -3.17e-05 | -0.00039 |
| p1_h1 | warm_up | T steel_face | K | 60 | 312.285557 | 312.283827 | 0.00173 | 5.54e-06 | -0.00015 |
| p1_h1 | warm_up | T copper_centre | K | 90 | 327.566763 | 327.576265 | -0.0095 | -2.90e-05 | -0.00048 |
| p1_h1 | warm_up | T copper_corner | K | 90 | 326.018383 | 326.029308 | -0.0109 | -3.35e-05 | -0.00054 |
| p1_h1 | warm_up | T steel_corner | K | 90 | 313.472723 | 313.470974 | 0.00175 | 5.58e-06 | -0.011 |
| p1_h1 | warm_up | T plate_middle | K | 90 | 297.190171 | 297.188724 | 0.00145 | 4.87e-06 | 2.8e-05 |
| p1_h1 | warm_up | T copper_face | K | 90 | 326.773187 | 326.783285 | -0.0101 | -3.09e-05 | -0.00045 |
| p1_h1 | warm_up | T steel_face | K | 90 | 317.508285 | 317.50677 | 0.00151 | 4.77e-06 | -0.00012 |
| p1_h1 | warm_up | T copper_centre | K | 120 | 332.235395 | 332.244863 | -0.00947 | -2.85e-05 | -0.00067 |
| p1_h1 | warm_up | T copper_corner | K | 120 | 330.654427 | 330.665355 | -0.0109 | -3.31e-05 | -0.00072 |
| p1_h1 | warm_up | T steel_corner | K | 120 | 317.822519 | 317.821044 | 0.00147 | 4.64e-06 | -0.012 |
| p1_h1 | warm_up | T plate_middle | K | 120 | 299.443761 | 299.442216 | 0.00155 | 5.16e-06 | 0.00012 |
| p1_h1 | warm_up | T copper_face | K | 120 | 331.415881 | 331.42594 | -0.0101 | -3.04e-05 | -0.00063 |
| p1_h1 | warm_up | T steel_face | K | 120 | 321.854669 | 321.853244 | 0.00143 | 4.43e-06 | -0.00017 |
| p1_h1 | warm_up | T copper_centre | K | 150 | 336.247052 | 336.2567 | -0.00965 | -2.87e-05 | -0.00067 |
| p1_h1 | warm_up | T copper_corner | K | 150 | 334.644537 | 334.655665 | -0.0111 | -3.33e-05 | -0.00072 |
| p1_h1 | warm_up | T steel_corner | K | 150 | 321.622684 | 321.621568 | 0.00112 | 3.47e-06 | -0.012 |
| p1_h1 | warm_up | T plate_middle | K | 150 | 301.609356 | 301.607889 | 0.00147 | 4.86e-06 | 0.00011 |
| p1_h1 | warm_up | T copper_face | K | 150 | 335.409155 | 335.419384 | -0.0102 | -3.05e-05 | -0.00063 |
| p1_h1 | warm_up | T steel_face | K | 150 | 325.637281 | 325.636092 | 0.00119 | 3.65e-06 | -0.00011 |
| p1_h1 | warm_up | T copper_centre | K | 180 | 339.774489 | 339.784054 | -0.00957 | -2.82e-05 | -0.00071 |
| p1_h1 | warm_up | T copper_corner | K | 180 | 338.155442 | 338.166508 | -0.0111 | -3.27e-05 | -0.00076 |
| p1_h1 | warm_up | T steel_corner | K | 180 | 324.987639 | 324.986655 | 0.000984 | 3.03e-06 | -0.012 |
| p1_h1 | warm_up | T plate_middle | K | 180 | 303.614656 | 303.613526 | 0.00113 | 3.72e-06 | 8.9e-05 |
| p1_h1 | warm_up | T copper_face | K | 180 | 338.922161 | 338.932307 | -0.0101 | -2.99e-05 | -0.00066 |
| p1_h1 | warm_up | T steel_face | K | 180 | 328.984705 | 328.983569 | 0.00114 | 3.45e-06 | -8.3e-05 |
| p1_h1 | warm_up | T copper_centre | K | 210 | 342.907517 | 342.916977 | -0.00946 | -2.76e-05 | -0.00059 |
| p1_h1 | warm_up | T copper_corner | K | 210 | 341.274763 | 341.28574 | -0.011 | -3.22e-05 | -0.00064 |
| p1_h1 | warm_up | T steel_corner | K | 210 | 327.985877 | 327.984951 | 0.000926 | 2.82e-06 | -0.012 |
| p1_h1 | warm_up | T plate_middle | K | 210 | 305.440339 | 305.439505 | 0.000834 | 2.73e-06 | 8.3e-05 |
| p1_h1 | warm_up | T copper_face | K | 210 | 342.043146 | 342.053187 | -0.01 | -2.94e-05 | -0.00053 |
| p1_h1 | warm_up | T steel_face | K | 210 | 331.967413 | 331.966299 | 0.00111 | 3.36e-06 | 6.4e-05 |
| p1_h1 | warm_up | T copper_centre | K | 240 | 345.703232 | 345.712791 | -0.00956 | -2.77e-05 | -0.00062 |
| p1_h1 | warm_up | T copper_corner | K | 240 | 344.058658 | 344.069743 | -0.0111 | -3.22e-05 | -0.00067 |
| p1_h1 | warm_up | T steel_corner | K | 240 | 330.665343 | 330.664613 | 0.00073 | 2.21e-06 | -0.012 |
| p1_h1 | warm_up | T plate_middle | K | 240 | 307.089153 | 307.088568 | 0.000585 | 1.91e-06 | 8.2e-05 |
| p1_h1 | warm_up | T copper_face | K | 240 | 344.828457 | 344.838594 | -0.0101 | -2.94e-05 | -0.00056 |
| p1_h1 | warm_up | T steel_face | K | 240 | 334.633253 | 334.632314 | 0.000939 | 2.81e-06 | 7.9e-05 |
| p1_h1 | warm_up | T copper_centre | K | 270 | 348.20351 | 348.21347 | -0.00996 | -2.86e-05 | -0.00097 |
| p1_h1 | warm_up | T copper_corner | K | 270 | 346.548545 | 346.560035 | -0.0115 | -3.32e-05 | -0.001 |
| p1_h1 | warm_up | T steel_corner | K | 270 | 333.0634 | 333.063127 | 0.000274 | 8.22e-07 | -0.012 |
| p1_h1 | warm_up | T plate_middle | K | 270 | 308.57243 | 308.572177 | 0.000253 | 8.19e-07 | -7.5e-05 |
| p1_h1 | warm_up | T copper_face | K | 270 | 347.319584 | 347.330116 | -0.0105 | -3.03e-05 | -0.00091 |
| p1_h1 | warm_up | T steel_face | K | 270 | 337.019272 | 337.018772 | 0.0005 | 1.49e-06 | -0.00021 |
| p1_h1 | warm_up | T copper_centre | K | 300 | 350.44199 | 350.452163 | -0.0102 | -2.90e-05 | -0.0011 |
| p1_h1 | warm_up | T copper_corner | K | 300 | 348.777799 | 348.789508 | -0.0117 | -3.36e-05 | -0.0012 |
| p1_h1 | warm_up | T steel_corner | K | 300 | 335.211125 | 335.211122 | 3.34e-06 | 9.95e-09 | -0.012 |
| p1_h1 | warm_up | T plate_middle | K | 300 | 309.904241 | 309.904213 | 2.83e-05 | 9.12e-08 | -0.00017 |
| p1_h1 | warm_up | T copper_face | K | 300 | 349.549939 | 349.56068 | -0.0107 | -3.07e-05 | -0.0011 |
| p1_h1 | warm_up | T steel_face | K | 300 | 339.156295 | 339.156051 | 0.000244 | 7.19e-07 | -0.00032 |
| p1_h2 | steady | T max | K |  | 370.354163 | 370.385206 | -0.031 | -8.38e-05 | -0.00081 |
| p1_h2 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p1_h2 | steady | heat flow cold | W |  | 15.4909629 | 15.4908232 | 0.00014 | 9.02e-06 | 1.8e-05 |
| p1_h2 | steady | heat flow top | W |  | 4.50903707 | 4.50917677 | -0.00014 | -3.10e-05 | -1.8e-05 |
| p1_h2 | steady | heat flow joint from copper into steel | W |  | 19.2364001 | 19.2360466 | 0.000354 | 1.84e-05 | 8.2e-06 |
| p1_h2 | steady | heat flow joint from copper into steel (COMSOL: h_c times the jump) | W |  | 19.2364001 | 19.2360466 | 0.000354 | 1.84e-05 | 8.2e-06 |
| p1_h2 | steady | heat flow joint from steel into copper | W |  | -19.2364001 | -19.2360466 | -0.000354 | -1.84e-05 | -8.2e-06 |
| p1_h2 | warm_up | heat flow cold | W | 299.5 | 8.62486205 | 8.62489606 | -3.4e-05 | -3.94e-06 | -0.0001 |
| p1_h2 | warm_up | heat flow top | W | 299.5 | 2.95022331 | 2.95023775 | -1.44e-05 | -4.89e-06 | -4.1e-05 |
| p1_h2 | warm_up | heat flow joint from copper into steel | W | 299.5 | 18.4545515 | 18.4542675 | 0.000284 | 1.54e-05 | -1.5e-05 |
| p1_h2 | warm_up | heat flow joint from copper into steel (COMSOL: h_c times the jump) | W | 299.5 | 18.4545515 | 18.4542621 | 0.000289 | 1.57e-05 | -1.4e-05 |
| p1_h2 | warm_up | heat flow joint from steel into copper | W | 299.5 | -18.4545515 | -18.4542675 | -0.000284 | -1.54e-05 | 1.5e-05 |
| p1_h2 | steady | heat flow cold + top | W |  | 20 | 20 | 2.19e-11 | 1.10e-12 |  |
| p1_h2 | steady | T copper_face - T steel_face | K |  | 11.1755263 | 11.2036272 | -0.0281 | -2.51e-03 | -0.00098 |
| p1_h2 | steady | T copper_centre | K |  | 369.730086 | 369.76562 | -0.0355 | -9.61e-05 | -0.00085 |
| p1_h2 | steady | T copper_corner | K |  | 367.990105 | 368.023995 | -0.0339 | -9.21e-05 | -0.00089 |
| p1_h2 | steady | T steel_corner | K |  | 353.851286 | 353.747769 | 0.104 | 2.93e-04 | -0.013 |
| p1_h2 | steady | T plate_middle | K |  | 321.42664 | 321.424612 | 0.00203 | 6.31e-06 | 5.4e-05 |
| p1_h2 | steady | T copper_face | K |  | 368.770354 | 368.804509 | -0.0342 | -9.26e-05 | -0.00076 |
| p1_h2 | steady | T steel_face | K |  | 357.594828 | 357.600882 | -0.00605 | -1.69e-05 | 0.00022 |
| p1_h2 | warm_up | T copper_face - T steel_face | K | 30 | 7.62571094 | 7.65533494 | -0.0296 | -3.87e-03 | -0.00028 |
| p1_h2 | warm_up | T copper_face - T steel_face | K | 60 | 8.7562237 | 8.78542629 | -0.0292 | -3.32e-03 | -0.00023 |
| p1_h2 | warm_up | T copper_face - T steel_face | K | 90 | 9.24740589 | 9.276515 | -0.0291 | -3.14e-03 | -0.00033 |
| p1_h2 | warm_up | T copper_face - T steel_face | K | 120 | 9.54361134 | 9.57269675 | -0.0291 | -3.04e-03 | -0.00046 |
| p1_h2 | warm_up | T copper_face - T steel_face | K | 150 | 9.75421967 | 9.78329227 | -0.0291 | -2.97e-03 | -0.00052 |
| p1_h2 | warm_up | T copper_face - T steel_face | K | 180 | 9.91978336 | 9.94873797 | -0.029 | -2.91e-03 | -0.00057 |
| p1_h2 | warm_up | T copper_face - T steel_face | K | 210 | 10.05806 | 10.0868877 | -0.0288 | -2.86e-03 | -0.0006 |
| p1_h2 | warm_up | T copper_face - T steel_face | K | 240 | 10.1775425 | 10.2062798 | -0.0287 | -2.82e-03 | -0.00064 |
| p1_h2 | warm_up | T copper_face - T steel_face | K | 270 | 10.2826649 | 10.3113444 | -0.0287 | -2.78e-03 | -0.0007 |
| p1_h2 | warm_up | T copper_face - T steel_face | K | 300 | 10.3760121 | 10.4046287 | -0.0286 | -2.75e-03 | -0.00073 |
| p1_h2 | warm_up | T copper_centre | K | 30 | 313.440865 | 313.466506 | -0.0256 | -8.18e-05 | -0.00041 |
| p1_h2 | warm_up | T copper_corner | K | 30 | 312.149219 | 312.174701 | -0.0255 | -8.16e-05 | -0.00047 |
| p1_h2 | warm_up | T steel_corner | K | 30 | 301.904149 | 301.807218 | 0.0969 | 3.21e-04 | -0.0099 |
| p1_h2 | warm_up | T plate_middle | K | 30 | 293.479968 | 293.479317 | 0.000651 | 2.22e-06 | 9.5e-06 |
| p1_h2 | warm_up | T copper_face | K | 30 | 312.79211 | 312.81721 | -0.0251 | -8.02e-05 | -0.0004 |
| p1_h2 | warm_up | T steel_face | K | 30 | 305.166399 | 305.161875 | 0.00452 | 1.48e-05 | -0.00012 |
| p1_h2 | warm_up | T copper_centre | K | 60 | 321.788931 | 321.818951 | -0.03 | -9.33e-05 | -0.00041 |
| p1_h2 | warm_up | T copper_corner | K | 60 | 320.306964 | 320.336187 | -0.0292 | -9.12e-05 | -0.00047 |
| p1_h2 | warm_up | T steel_corner | K | 60 | 308.438902 | 308.336968 | 0.102 | 3.31e-04 | -0.011 |
| p1_h2 | warm_up | T plate_middle | K | 60 | 295.045638 | 295.043202 | 0.00244 | 8.26e-06 | 3.4e-06 |
| p1_h2 | warm_up | T copper_face | K | 60 | 321.039964 | 321.069254 | -0.0293 | -9.12e-05 | -0.00039 |
| p1_h2 | warm_up | T steel_face | K | 60 | 312.283741 | 312.283827 | -8.67e-05 | -2.78e-07 | -0.00015 |
| p1_h2 | warm_up | T copper_centre | K | 90 | 327.544523 | 327.576265 | -0.0317 | -9.69e-05 | -0.00048 |
| p1_h2 | warm_up | T copper_corner | K | 90 | 325.998612 | 326.029308 | -0.0307 | -9.42e-05 | -0.00054 |
| p1_h2 | warm_up | T steel_corner | K | 90 | 313.57373 | 313.470974 | 0.103 | 3.28e-04 | -0.011 |
| p1_h2 | warm_up | T plate_middle | K | 90 | 297.192537 | 297.188724 | 0.00381 | 1.28e-05 | 2.8e-05 |
| p1_h2 | warm_up | T copper_face | K | 90 | 326.7524 | 326.783285 | -0.0309 | -9.45e-05 | -0.00045 |
| p1_h2 | warm_up | T steel_face | K | 90 | 317.504994 | 317.50677 | -0.00178 | -5.59e-06 | -0.00012 |
| p1_h2 | warm_up | T copper_centre | K | 120 | 332.212405 | 332.244863 | -0.0325 | -9.77e-05 | -0.00067 |
| p1_h2 | warm_up | T copper_corner | K | 120 | 330.634057 | 330.665355 | -0.0313 | -9.47e-05 | -0.00072 |
| p1_h2 | warm_up | T steel_corner | K | 120 | 317.924055 | 317.821044 | 0.103 | 3.24e-04 | -0.012 |
| p1_h2 | warm_up | T plate_middle | K | 120 | 299.44674 | 299.442216 | 0.00452 | 1.51e-05 | 0.00012 |
| p1_h2 | warm_up | T copper_face | K | 120 | 331.394427 | 331.42594 | -0.0315 | -9.51e-05 | -0.00063 |
| p1_h2 | warm_up | T steel_face | K | 120 | 321.850815 | 321.853244 | -0.00243 | -7.54e-06 | -0.00017 |
| p1_h2 | warm_up | T copper_centre | K | 150 | 336.223692 | 336.2567 | -0.033 | -9.82e-05 | -0.00067 |
| p1_h2 | warm_up | T copper_corner | K | 150 | 334.623888 | 334.655665 | -0.0318 | -9.50e-05 | -0.00072 |
| p1_h2 | warm_up | T steel_corner | K | 150 | 321.724591 | 321.621568 | 0.103 | 3.20e-04 | -0.012 |
| p1_h2 | warm_up | T plate_middle | K | 150 | 301.612645 | 301.607889 | 0.00476 | 1.58e-05 | 0.00011 |
| p1_h2 | warm_up | T copper_face | K | 150 | 335.387387 | 335.419384 | -0.032 | -9.54e-05 | -0.00063 |
| p1_h2 | warm_up | T steel_face | K | 150 | 325.633167 | 325.636092 | -0.00293 | -8.98e-06 | -0.00011 |
| p1_h2 | warm_up | T copper_centre | K | 180 | 339.750912 | 339.784054 | -0.0331 | -9.75e-05 | -0.00071 |
| p1_h2 | warm_up | T copper_corner | K | 180 | 338.134641 | 338.166508 | -0.0319 | -9.42e-05 | -0.00076 |
| p1_h2 | warm_up | T steel_corner | K | 180 | 325.089851 | 324.986655 | 0.103 | 3.18e-04 | -0.012 |
| p1_h2 | warm_up | T plate_middle | K | 180 | 303.618075 | 303.613526 | 0.00455 | 1.50e-05 | 8.9e-05 |
| p1_h2 | warm_up | T copper_face | K | 180 | 338.900218 | 338.932307 | -0.0321 | -9.47e-05 | -0.00066 |
| p1_h2 | warm_up | T steel_face | K | 180 | 328.980434 | 328.983569 | -0.00313 | -9.53e-06 | -8.3e-05 |
| p1_h2 | warm_up | T copper_centre | K | 210 | 342.88379 | 342.916977 | -0.0332 | -9.68e-05 | -0.00059 |
| p1_h2 | warm_up | T copper_corner | K | 210 | 341.253862 | 341.28574 | -0.0319 | -9.34e-05 | -0.00064 |
| p1_h2 | warm_up | T steel_corner | K | 210 | 328.088349 | 327.984951 | 0.103 | 3.15e-04 | -0.012 |
| p1_h2 | warm_up | T plate_middle | K | 210 | 305.443783 | 305.439505 | 0.00428 | 1.40e-05 | 8.3e-05 |
| p1_h2 | warm_up | T copper_face | K | 210 | 342.021084 | 342.053187 | -0.0321 | -9.39e-05 | -0.00053 |
| p1_h2 | warm_up | T steel_face | K | 210 | 331.963024 | 331.966299 | -0.00327 | -9.86e-06 | 6.4e-05 |
| p1_h2 | warm_up | T copper_centre | K | 240 | 345.679382 | 345.712791 | -0.0334 | -9.66e-05 | -0.00062 |
| p1_h2 | warm_up | T copper_corner | K | 240 | 344.037679 | 344.069743 | -0.0321 | -9.32e-05 | -0.00067 |
| p1_h2 | warm_up | T steel_corner | K | 240 | 330.768036 | 330.664613 | 0.103 | 3.13e-04 | -0.012 |
| p1_h2 | warm_up | T plate_middle | K | 240 | 307.092567 | 307.088568 | 0.004 | 1.30e-05 | 8.2e-05 |
| p1_h2 | warm_up | T copper_face | K | 240 | 344.806301 | 344.838594 | -0.0323 | -9.36e-05 | -0.00056 |
| p1_h2 | warm_up | T steel_face | K | 240 | 334.628758 | 334.632314 | -0.00356 | -1.06e-05 | 7.9e-05 |
| p1_h2 | warm_up | T copper_centre | K | 270 | 348.179549 | 348.21347 | -0.0339 | -9.74e-05 | -0.00097 |
| p1_h2 | warm_up | T copper_corner | K | 270 | 346.527491 | 346.560035 | -0.0325 | -9.39e-05 | -0.001 |
| p1_h2 | warm_up | T steel_corner | K | 270 | 333.166278 | 333.063127 | 0.103 | 3.10e-04 | -0.012 |
| p1_h2 | warm_up | T plate_middle | K | 270 | 308.575783 | 308.572177 | 0.00361 | 1.17e-05 | -7.5e-05 |
| p1_h2 | warm_up | T copper_face | K | 270 | 347.29734 | 347.330116 | -0.0328 | -9.44e-05 | -0.00091 |
| p1_h2 | warm_up | T steel_face | K | 270 | 337.014675 | 337.018772 | -0.0041 | -1.22e-05 | -0.00021 |
| p1_h2 | warm_up | T copper_centre | K | 300 | 350.417922 | 350.452163 | -0.0342 | -9.77e-05 | -0.0011 |
| p1_h2 | warm_up | T copper_corner | K | 300 | 348.756671 | 348.789508 | -0.0328 | -9.41e-05 | -0.0012 |
| p1_h2 | warm_up | T steel_corner | K | 300 | 335.314156 | 335.211122 | 0.103 | 3.07e-04 | -0.012 |
| p1_h2 | warm_up | T plate_middle | K | 300 | 309.90752 | 309.904213 | 0.00331 | 1.07e-05 | -0.00017 |
| p1_h2 | warm_up | T copper_face | K | 300 | 349.527608 | 349.56068 | -0.0331 | -9.46e-05 | -0.0011 |
| p1_h2 | warm_up | T steel_face | K | 300 | 339.151595 | 339.156051 | -0.00446 | -1.31e-05 | -0.00032 |
| p1_h4 | steady | T max | K |  | 370.313869 | 370.385206 | -0.0713 | -1.93e-04 | -0.00081 |
| p1_h4 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p1_h4 | steady | heat flow cold | W |  | 15.490983 | 15.4908232 | 0.00016 | 1.03e-05 | 1.8e-05 |
| p1_h4 | steady | heat flow top | W |  | 4.50901697 | 4.50917677 | -0.00016 | -3.54e-05 | -1.8e-05 |
| p1_h4 | steady | heat flow joint from copper into steel | W |  | 19.2369449 | 19.2360466 | 0.000898 | 4.67e-05 | 8.2e-06 |
| p1_h4 | steady | heat flow joint from copper into steel (COMSOL: h_c times the jump) | W |  | 19.2369449 | 19.2360466 | 0.000898 | 4.67e-05 | 8.2e-06 |
| p1_h4 | steady | heat flow joint from steel into copper | W |  | -19.2369449 | -19.2360466 | -0.000898 | -4.67e-05 | -8.2e-06 |
| p1_h4 | warm_up | heat flow cold | W | 299.5 | 8.62553013 | 8.62489606 | 0.000634 | 7.35e-05 | -0.0001 |
| p1_h4 | warm_up | heat flow top | W | 299.5 | 2.9505834 | 2.95023775 | 0.000346 | 1.17e-04 | -4.1e-05 |
| p1_h4 | warm_up | heat flow joint from copper into steel | W | 299.5 | 18.455124 | 18.4542675 | 0.000857 | 4.64e-05 | -1.5e-05 |
| p1_h4 | warm_up | heat flow joint from copper into steel (COMSOL: h_c times the jump) | W | 299.5 | 18.455124 | 18.4542621 | 0.000862 | 4.67e-05 | -1.4e-05 |
| p1_h4 | warm_up | heat flow joint from steel into copper | W | 299.5 | -18.455124 | -18.4542675 | -0.000857 | -4.64e-05 | 1.5e-05 |
| p1_h4 | steady | heat flow cold + top | W |  | 20 | 20 | 6.81e-12 | 3.40e-13 |  |
| p1_h4 | steady | T copper_face - T steel_face | K |  | 11.1333804 | 11.2036272 | -0.0702 | -6.27e-03 | -0.00098 |
| p1_h4 | steady | T copper_centre | K |  | 369.688501 | 369.76562 | -0.0771 | -2.09e-04 | -0.00085 |
| p1_h4 | steady | T copper_corner | K |  | 367.94323 | 368.023995 | -0.0808 | -2.19e-04 | -0.00089 |
| p1_h4 | steady | T steel_corner | K |  | 353.98272 | 353.747769 | 0.235 | 6.64e-04 | -0.013 |
| p1_h4 | steady | T plate_middle | K |  | 321.426112 | 321.424612 | 0.0015 | 4.67e-06 | 5.4e-05 |
| p1_h4 | steady | T copper_face | K |  | 368.716163 | 368.804509 | -0.0883 | -2.40e-04 | -0.00076 |
| p1_h4 | steady | T steel_face | K |  | 357.582783 | 357.600882 | -0.0181 | -5.06e-05 | 0.00022 |
| p1_h4 | warm_up | T copper_face - T steel_face | K | 30 | 7.59154479 | 7.65533494 | -0.0638 | -8.33e-03 | -0.00028 |
| p1_h4 | warm_up | T copper_face - T steel_face | K | 60 | 8.7162312 | 8.78542629 | -0.0692 | -7.88e-03 | -0.00023 |
| p1_h4 | warm_up | T copper_face - T steel_face | K | 90 | 9.20599489 | 9.276515 | -0.0705 | -7.60e-03 | -0.00033 |
| p1_h4 | warm_up | T copper_face - T steel_face | K | 120 | 9.50171037 | 9.57269675 | -0.071 | -7.42e-03 | -0.00046 |
| p1_h4 | warm_up | T copper_face - T steel_face | K | 150 | 9.71210594 | 9.78329227 | -0.0712 | -7.28e-03 | -0.00052 |
| p1_h4 | warm_up | T copper_face - T steel_face | K | 180 | 9.87757596 | 9.94873797 | -0.0712 | -7.15e-03 | -0.00057 |
| p1_h4 | warm_up | T copper_face - T steel_face | K | 210 | 10.0158188 | 10.0868877 | -0.0711 | -7.05e-03 | -0.0006 |
| p1_h4 | warm_up | T copper_face - T steel_face | K | 240 | 10.1352975 | 10.2062798 | -0.071 | -6.95e-03 | -0.00064 |
| p1_h4 | warm_up | T copper_face - T steel_face | K | 270 | 10.24043 | 10.3113444 | -0.0709 | -6.88e-03 | -0.0007 |
| p1_h4 | warm_up | T copper_face - T steel_face | K | 300 | 10.3337925 | 10.4046287 | -0.0708 | -6.81e-03 | -0.00073 |
| p1_h4 | warm_up | T copper_centre | K | 30 | 313.418312 | 313.466506 | -0.0482 | -1.54e-04 | -0.00041 |
| p1_h4 | warm_up | T copper_corner | K | 30 | 312.121524 | 312.174701 | -0.0532 | -1.70e-04 | -0.00047 |
| p1_h4 | warm_up | T steel_corner | K | 30 | 302.039627 | 301.807218 | 0.232 | 7.70e-04 | -0.0099 |
| p1_h4 | warm_up | T plate_middle | K | 30 | 293.477272 | 293.479317 | -0.00204 | -6.97e-06 | 9.5e-06 |
| p1_h4 | warm_up | T copper_face | K | 30 | 312.760907 | 312.81721 | -0.0563 | -1.80e-04 | -0.0004 |
| p1_h4 | warm_up | T steel_face | K | 30 | 305.169362 | 305.161875 | 0.00749 | 2.45e-05 | -0.00012 |
| p1_h4 | warm_up | T copper_centre | K | 60 | 321.756357 | 321.818951 | -0.0626 | -1.94e-04 | -0.00041 |
| p1_h4 | warm_up | T copper_corner | K | 60 | 320.269846 | 320.336187 | -0.0663 | -2.07e-04 | -0.00047 |
| p1_h4 | warm_up | T steel_corner | K | 60 | 308.577559 | 308.336968 | 0.241 | 7.80e-04 | -0.011 |
| p1_h4 | warm_up | T plate_middle | K | 60 | 295.043954 | 295.043202 | 0.000752 | 2.55e-06 | 3.4e-06 |
| p1_h4 | warm_up | T copper_face | K | 60 | 320.997283 | 321.069254 | -0.072 | -2.24e-04 | -0.00039 |
| p1_h4 | warm_up | T steel_face | K | 60 | 312.281052 | 312.283827 | -0.00278 | -8.89e-06 | -0.00015 |
| p1_h4 | warm_up | T copper_centre | K | 90 | 327.508333 | 327.576265 | -0.0679 | -2.07e-04 | -0.00048 |
| p1_h4 | warm_up | T copper_corner | K | 90 | 325.957972 | 326.029308 | -0.0713 | -2.19e-04 | -0.00054 |
| p1_h4 | warm_up | T steel_corner | K | 90 | 313.711536 | 313.470974 | 0.241 | 7.67e-04 | -0.011 |
| p1_h4 | warm_up | T plate_middle | K | 90 | 297.192764 | 297.188724 | 0.00404 | 1.36e-05 | 2.8e-05 |
| p1_h4 | warm_up | T copper_face | K | 90 | 326.705571 | 326.783285 | -0.0777 | -2.38e-04 | -0.00045 |
| p1_h4 | warm_up | T steel_face | K | 90 | 317.499576 | 317.50677 | -0.00719 | -2.27e-05 | -0.00012 |
| p1_h4 | warm_up | T copper_centre | K | 120 | 332.174898 | 332.244863 | -0.07 | -2.11e-04 | -0.00067 |
| p1_h4 | warm_up | T copper_corner | K | 120 | 330.592055 | 330.665355 | -0.0733 | -2.22e-04 | -0.00072 |
| p1_h4 | warm_up | T steel_corner | K | 120 | 318.061166 | 317.821044 | 0.24 | 7.56e-04 | -0.012 |
| p1_h4 | warm_up | T plate_middle | K | 120 | 299.448344 | 299.442216 | 0.00613 | 2.05e-05 | 0.00012 |
| p1_h4 | warm_up | T copper_face | K | 120 | 331.345996 | 331.42594 | -0.0799 | -2.41e-04 | -0.00063 |
| p1_h4 | warm_up | T steel_face | K | 120 | 321.844285 | 321.853244 | -0.00896 | -2.78e-05 | -0.00017 |
| p1_h4 | warm_up | T copper_centre | K | 150 | 336.185699 | 336.2567 | -0.071 | -2.11e-04 | -0.00067 |
| p1_h4 | warm_up | T copper_corner | K | 150 | 334.581328 | 334.655665 | -0.0743 | -2.22e-04 | -0.00072 |
| p1_h4 | warm_up | T steel_corner | K | 150 | 321.861294 | 321.621568 | 0.24 | 7.45e-04 | -0.012 |
| p1_h4 | warm_up | T plate_middle | K | 150 | 301.615039 | 301.607889 | 0.00715 | 2.37e-05 | 0.00011 |
| p1_h4 | warm_up | T copper_face | K | 150 | 335.338268 | 335.419384 | -0.0811 | -2.42e-04 | -0.00063 |
| p1_h4 | warm_up | T steel_face | K | 150 | 325.626162 | 325.636092 | -0.00993 | -3.05e-05 | -0.00011 |
| p1_h4 | warm_up | T copper_centre | K | 180 | 339.712753 | 339.784054 | -0.0713 | -2.10e-04 | -0.00071 |
| p1_h4 | warm_up | T copper_corner | K | 180 | 338.091842 | 338.166508 | -0.0747 | -2.21e-04 | -0.00076 |
| p1_h4 | warm_up | T steel_corner | K | 180 | 325.226308 | 324.986655 | 0.24 | 7.37e-04 | -0.012 |
| p1_h4 | warm_up | T plate_middle | K | 180 | 303.620853 | 303.613526 | 0.00733 | 2.41e-05 | 8.9e-05 |
| p1_h4 | warm_up | T copper_face | K | 180 | 338.85077 | 338.932307 | -0.0815 | -2.41e-04 | -0.00066 |
| p1_h4 | warm_up | T steel_face | K | 180 | 328.973194 | 328.983569 | -0.0104 | -3.15e-05 | -8.3e-05 |
| p1_h4 | warm_up | T copper_centre | K | 210 | 342.845586 | 342.916977 | -0.0714 | -2.08e-04 | -0.00059 |
| p1_h4 | warm_up | T copper_corner | K | 210 | 341.210953 | 341.28574 | -0.0748 | -2.19e-04 | -0.00064 |
| p1_h4 | warm_up | T steel_corner | K | 210 | 328.224632 | 327.984951 | 0.24 | 7.31e-04 | -0.012 |
| p1_h4 | warm_up | T plate_middle | K | 210 | 305.446701 | 305.439505 | 0.0072 | 2.36e-05 | 8.3e-05 |
| p1_h4 | warm_up | T copper_face | K | 210 | 341.971452 | 342.053187 | -0.0817 | -2.39e-04 | -0.00053 |
| p1_h4 | warm_up | T steel_face | K | 210 | 331.955633 | 331.966299 | -0.0107 | -3.21e-05 | 6.4e-05 |
| p1_h4 | warm_up | T copper_centre | K | 240 | 345.641172 | 345.712791 | -0.0716 | -2.07e-04 | -0.00062 |
| p1_h4 | warm_up | T copper_corner | K | 240 | 343.994701 | 344.069743 | -0.075 | -2.18e-04 | -0.00067 |
| p1_h4 | warm_up | T steel_corner | K | 240 | 330.90417 | 330.664613 | 0.24 | 7.24e-04 | -0.012 |
| p1_h4 | warm_up | T plate_middle | K | 240 | 307.095485 | 307.088568 | 0.00692 | 2.25e-05 | 8.2e-05 |
| p1_h4 | warm_up | T copper_face | K | 240 | 344.756537 | 344.838594 | -0.0821 | -2.38e-04 | -0.00056 |
| p1_h4 | warm_up | T steel_face | K | 240 | 334.62124 | 334.632314 | -0.0111 | -3.31e-05 | 7.9e-05 |
| p1_h4 | warm_up | T copper_centre | K | 270 | 348.14133 | 348.21347 | -0.0721 | -2.07e-04 | -0.00097 |
| p1_h4 | warm_up | T copper_corner | K | 270 | 346.48445 | 346.560035 | -0.0756 | -2.18e-04 | -0.001 |
| p1_h4 | warm_up | T steel_corner | K | 270 | 333.302264 | 333.063127 | 0.239 | 7.18e-04 | -0.012 |
| p1_h4 | warm_up | T plate_middle | K | 270 | 308.578624 | 308.572177 | 0.00645 | 2.09e-05 | -7.5e-05 |
| p1_h4 | warm_up | T copper_face | K | 270 | 347.247457 | 347.330116 | -0.0827 | -2.38e-04 | -0.00091 |
| p1_h4 | warm_up | T steel_face | K | 270 | 337.007027 | 337.018772 | -0.0117 | -3.48e-05 | -0.00021 |
| p1_h4 | warm_up | T copper_centre | K | 300 | 350.379676 | 350.452163 | -0.0725 | -2.07e-04 | -0.0011 |
| p1_h4 | warm_up | T copper_corner | K | 300 | 348.713553 | 348.789508 | -0.076 | -2.18e-04 | -0.0012 |
| p1_h4 | warm_up | T steel_corner | K | 300 | 335.449985 | 335.211122 | 0.239 | 7.13e-04 | -0.012 |
| p1_h4 | warm_up | T plate_middle | K | 300 | 309.910242 | 309.904213 | 0.00603 | 1.95e-05 | -0.00017 |
| p1_h4 | warm_up | T copper_face | K | 300 | 349.477599 | 349.56068 | -0.0831 | -2.38e-04 | -0.0011 |
| p1_h4 | warm_up | T steel_face | K | 300 | 339.143806 | 339.156051 | -0.0122 | -3.61e-05 | -0.00032 |
| p2_h2 | steady | T max | K |  | 370.384826 | 370.385206 | -0.000379 | -1.02e-06 | -0.00081 |
| p2_h2 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p2_h2 | steady | heat flow cold | W |  | 15.4908326 | 15.4908232 | 9.34e-06 | 6.03e-07 | 1.8e-05 |
| p2_h2 | steady | heat flow top | W |  | 4.50916743 | 4.50917677 | -9.34e-06 | -2.07e-06 | -1.8e-05 |
| p2_h2 | steady | heat flow joint from copper into steel | W |  | 19.2360505 | 19.2360466 | 3.84e-06 | 2.00e-07 | 8.2e-06 |
| p2_h2 | steady | heat flow joint from copper into steel (COMSOL: h_c times the jump) | W |  | 19.2360505 | 19.2360466 | 3.84e-06 | 2.00e-07 | 8.2e-06 |
| p2_h2 | steady | heat flow joint from steel into copper | W |  | -19.2360505 | -19.2360466 | -3.84e-06 | -2.00e-07 | -8.2e-06 |
| p2_h2 | warm_up | heat flow cold | W | 299.5 | 8.62434432 | 8.62489606 | -0.000552 | -6.40e-05 | -0.0001 |
| p2_h2 | warm_up | heat flow top | W | 299.5 | 2.95008695 | 2.95023775 | -0.000151 | -5.11e-05 | -4.1e-05 |
| p2_h2 | warm_up | heat flow joint from copper into steel | W | 299.5 | 18.4541666 | 18.4542675 | -0.000101 | -5.46e-06 | -1.5e-05 |
| p2_h2 | warm_up | heat flow joint from copper into steel (COMSOL: h_c times the jump) | W | 299.5 | 18.4541666 | 18.4542621 | -9.55e-05 | -5.17e-06 | -1.4e-05 |
| p2_h2 | warm_up | heat flow joint from steel into copper | W | 299.5 | -18.4541666 | -18.4542675 | 0.000101 | 5.46e-06 | 1.5e-05 |
| p2_h2 | steady | heat flow cold + top | W |  | 20 | 20 | 2.6e-11 | 1.30e-12 |  |
| p2_h2 | steady | T copper_face - T steel_face | K |  | 11.202912 | 11.2036272 | -0.000715 | -6.38e-05 | -0.00098 |
| p2_h2 | steady | T copper_centre | K |  | 369.765233 | 369.76562 | -0.000387 | -1.05e-06 | -0.00085 |
| p2_h2 | steady | T copper_corner | K |  | 368.023405 | 368.023995 | -0.00059 | -1.60e-06 | -0.00089 |
| p2_h2 | steady | T steel_corner | K |  | 353.74611 | 353.747769 | -0.00166 | -4.69e-06 | -0.013 |
| p2_h2 | steady | T plate_middle | K |  | 321.424623 | 321.424612 | 1.1e-05 | 3.42e-08 | 5.4e-05 |
| p2_h2 | steady | T copper_face | K |  | 368.804173 | 368.804509 | -0.000336 | -9.12e-07 | -0.00076 |
| p2_h2 | steady | T steel_face | K |  | 357.601261 | 357.600882 | 0.000379 | 1.06e-06 | 0.00022 |
| p2_h2 | warm_up | T copper_face - T steel_face | K | 30 | 7.65316311 | 7.65533494 | -0.00217 | -2.84e-04 | -0.00028 |
| p2_h2 | warm_up | T copper_face - T steel_face | K | 60 | 8.78432956 | 8.78542629 | -0.0011 | -1.25e-04 | -0.00023 |
| p2_h2 | warm_up | T copper_face - T steel_face | K | 90 | 9.27563174 | 9.276515 | -0.000883 | -9.52e-05 | -0.00033 |
| p2_h2 | warm_up | T copper_face - T steel_face | K | 120 | 9.57186658 | 9.57269675 | -0.00083 | -8.67e-05 | -0.00046 |
| p2_h2 | warm_up | T copper_face - T steel_face | K | 150 | 9.78245778 | 9.78329227 | -0.000834 | -8.53e-05 | -0.00052 |
| p2_h2 | warm_up | T copper_face - T steel_face | K | 180 | 9.94797329 | 9.94873797 | -0.000765 | -7.69e-05 | -0.00057 |
| p2_h2 | warm_up | T copper_face - T steel_face | K | 210 | 10.086185 | 10.0868877 | -0.000703 | -6.97e-05 | -0.0006 |
| p2_h2 | warm_up | T copper_face - T steel_face | K | 240 | 10.2055967 | 10.2062798 | -0.000683 | -6.69e-05 | -0.00064 |
| p2_h2 | warm_up | T copper_face - T steel_face | K | 270 | 10.3106489 | 10.3113444 | -0.000696 | -6.75e-05 | -0.0007 |
| p2_h2 | warm_up | T copper_face - T steel_face | K | 300 | 10.40393 | 10.4046287 | -0.000699 | -6.72e-05 | -0.00073 |
| p2_h2 | warm_up | T copper_centre | K | 30 | 313.461264 | 313.466506 | -0.00524 | -1.67e-05 | -0.00041 |
| p2_h2 | warm_up | T copper_corner | K | 30 | 312.169628 | 312.174701 | -0.00507 | -1.63e-05 | -0.00047 |
| p2_h2 | warm_up | T steel_corner | K | 30 | 301.803593 | 301.807218 | -0.00363 | -1.20e-05 | -0.0099 |
| p2_h2 | warm_up | T plate_middle | K | 30 | 293.480165 | 293.479317 | 0.000848 | 2.89e-06 | 9.5e-06 |
| p2_h2 | warm_up | T copper_face | K | 30 | 312.812142 | 312.81721 | -0.00507 | -1.62e-05 | -0.0004 |
| p2_h2 | warm_up | T steel_face | K | 30 | 305.158979 | 305.161875 | -0.0029 | -9.49e-06 | -0.00012 |
| p2_h2 | warm_up | T copper_centre | K | 60 | 321.816071 | 321.818951 | -0.00288 | -8.95e-06 | -0.00041 |
| p2_h2 | warm_up | T copper_corner | K | 60 | 320.333252 | 320.336187 | -0.00293 | -9.16e-06 | -0.00047 |
| p2_h2 | warm_up | T steel_corner | K | 60 | 308.333756 | 308.336968 | -0.00321 | -1.04e-05 | -0.011 |
| p2_h2 | warm_up | T plate_middle | K | 60 | 295.043909 | 295.043202 | 0.000707 | 2.40e-06 | 3.4e-06 |
| p2_h2 | warm_up | T copper_face | K | 60 | 321.066458 | 321.069254 | -0.0028 | -8.71e-06 | -0.00039 |
| p2_h2 | warm_up | T steel_face | K | 60 | 312.282128 | 312.283827 | -0.0017 | -5.44e-06 | -0.00015 |
| p2_h2 | warm_up | T copper_centre | K | 90 | 327.574119 | 327.576265 | -0.00215 | -6.55e-06 | -0.00048 |
| p2_h2 | warm_up | T copper_corner | K | 90 | 326.02704 | 326.029308 | -0.00227 | -6.96e-06 | -0.00054 |
| p2_h2 | warm_up | T steel_corner | K | 90 | 313.467953 | 313.470974 | -0.00302 | -9.64e-06 | -0.011 |
| p2_h2 | warm_up | T plate_middle | K | 90 | 297.189395 | 297.188724 | 0.000671 | 2.26e-06 | 2.8e-05 |
| p2_h2 | warm_up | T copper_face | K | 90 | 326.781203 | 326.783285 | -0.00208 | -6.37e-06 | -0.00045 |
| p2_h2 | warm_up | T steel_face | K | 90 | 317.505572 | 317.50677 | -0.0012 | -3.77e-06 | -0.00012 |
| p2_h2 | warm_up | T copper_centre | K | 120 | 332.243018 | 332.244863 | -0.00185 | -5.55e-06 | -0.00067 |
| p2_h2 | warm_up | T copper_corner | K | 120 | 330.663357 | 330.665355 | -0.002 | -6.04e-06 | -0.00072 |
| p2_h2 | warm_up | T steel_corner | K | 120 | 317.818091 | 317.821044 | -0.00295 | -9.29e-06 | -0.012 |
| p2_h2 | warm_up | T plate_middle | K | 120 | 299.442785 | 299.442216 | 0.000569 | 1.90e-06 | 0.00012 |
| p2_h2 | warm_up | T copper_face | K | 120 | 331.424155 | 331.42594 | -0.00179 | -5.39e-06 | -0.00063 |
| p2_h2 | warm_up | T steel_face | K | 120 | 321.852288 | 321.853244 | -0.000955 | -2.97e-06 | -0.00017 |
| p2_h2 | warm_up | T copper_centre | K | 150 | 336.254806 | 336.2567 | -0.00189 | -5.63e-06 | -0.00067 |
| p2_h2 | warm_up | T copper_corner | K | 150 | 334.653606 | 334.655665 | -0.00206 | -6.15e-06 | -0.00072 |
| p2_h2 | warm_up | T steel_corner | K | 150 | 321.61849 | 321.621568 | -0.00308 | -9.57e-06 | -0.012 |
| p2_h2 | warm_up | T plate_middle | K | 150 | 301.608285 | 301.607889 | 0.000396 | 1.31e-06 | 0.00011 |
| p2_h2 | warm_up | T copper_face | K | 150 | 335.417551 | 335.419384 | -0.00183 | -5.47e-06 | -0.00063 |
| p2_h2 | warm_up | T steel_face | K | 150 | 325.635093 | 325.636092 | -0.000999 | -3.07e-06 | -0.00011 |
| p2_h2 | warm_up | T copper_centre | K | 180 | 339.782319 | 339.784054 | -0.00173 | -5.10e-06 | -0.00071 |
| p2_h2 | warm_up | T copper_corner | K | 180 | 338.164593 | 338.166508 | -0.00191 | -5.66e-06 | -0.00076 |
| p2_h2 | warm_up | T steel_corner | K | 180 | 324.983621 | 324.986655 | -0.00303 | -9.34e-06 | -0.012 |
| p2_h2 | warm_up | T plate_middle | K | 180 | 303.613554 | 303.613526 | 2.84e-05 | 9.35e-08 | 8.9e-05 |
| p2_h2 | warm_up | T copper_face | K | 180 | 338.930627 | 338.932307 | -0.00168 | -4.96e-06 | -0.00066 |
| p2_h2 | warm_up | T steel_face | K | 180 | 328.982654 | 328.983569 | -0.000915 | -2.78e-06 | -8.3e-05 |
| p2_h2 | warm_up | T copper_centre | K | 210 | 342.915401 | 342.916977 | -0.00158 | -4.60e-06 | -0.00059 |
| p2_h2 | warm_up | T copper_corner | K | 210 | 341.283973 | 341.28574 | -0.00177 | -5.18e-06 | -0.00064 |
| p2_h2 | warm_up | T steel_corner | K | 210 | 327.982003 | 327.984951 | -0.00295 | -8.99e-06 | -0.012 |
| p2_h2 | warm_up | T plate_middle | K | 210 | 305.439241 | 305.439505 | -0.000263 | -8.62e-07 | 8.3e-05 |
| p2_h2 | warm_up | T copper_face | K | 210 | 342.051659 | 342.053187 | -0.00153 | -4.47e-06 | -0.00053 |
| p2_h2 | warm_up | T steel_face | K | 210 | 331.965474 | 331.966299 | -0.000825 | -2.49e-06 | 6.4e-05 |
| p2_h2 | warm_up | T copper_centre | K | 240 | 345.711159 | 345.712791 | -0.00163 | -4.72e-06 | -0.00062 |
| p2_h2 | warm_up | T copper_corner | K | 240 | 344.067917 | 344.069743 | -0.00183 | -5.31e-06 | -0.00067 |
| p2_h2 | warm_up | T steel_corner | K | 240 | 330.661596 | 330.664613 | -0.00302 | -9.13e-06 | -0.012 |
| p2_h2 | warm_up | T plate_middle | K | 240 | 307.088079 | 307.088568 | -0.000489 | -1.59e-06 | 8.2e-05 |
| p2_h2 | warm_up | T copper_face | K | 240 | 344.837009 | 344.838594 | -0.00158 | -4.60e-06 | -0.00056 |
| p2_h2 | warm_up | T steel_face | K | 240 | 334.631412 | 334.632314 | -0.000902 | -2.69e-06 | 7.9e-05 |
| p2_h2 | warm_up | T copper_centre | K | 270 | 348.211477 | 348.21347 | -0.00199 | -5.72e-06 | -0.00097 |
| p2_h2 | warm_up | T copper_corner | K | 270 | 346.557847 | 346.560035 | -0.00219 | -6.31e-06 | -0.001 |
| p2_h2 | warm_up | T steel_corner | K | 270 | 333.059768 | 333.063127 | -0.00336 | -1.01e-05 | -0.012 |
| p2_h2 | warm_up | T plate_middle | K | 270 | 308.571389 | 308.572177 | -0.000788 | -2.55e-06 | -7.5e-05 |
| p2_h2 | warm_up | T copper_face | K | 270 | 347.328171 | 347.330116 | -0.00194 | -5.60e-06 | -0.00091 |
| p2_h2 | warm_up | T steel_face | K | 270 | 337.017522 | 337.018772 | -0.00125 | -3.71e-06 | -0.00021 |
| p2_h2 | warm_up | T copper_centre | K | 300 | 350.449995 | 350.452163 | -0.00217 | -6.19e-06 | -0.0011 |
| p2_h2 | warm_up | T copper_corner | K | 300 | 348.787145 | 348.789508 | -0.00236 | -6.78e-06 | -0.0012 |
| p2_h2 | warm_up | T steel_corner | K | 300 | 335.207598 | 335.211122 | -0.00352 | -1.05e-05 | -0.012 |
| p2_h2 | warm_up | T plate_middle | K | 300 | 309.903238 | 309.904213 | -0.000975 | -3.14e-06 | -0.00017 |
| p2_h2 | warm_up | T copper_face | K | 300 | 349.558561 | 349.56068 | -0.00212 | -6.06e-06 | -0.0011 |
| p2_h2 | warm_up | T steel_face | K | 300 | 339.154631 | 339.156051 | -0.00142 | -4.19e-06 | -0.00032 |
| p2_h4_dt05 | steady | T max | K |  | 370.38341 | 370.385206 | -0.0018 | -4.85e-06 | -0.00081 |
| p2_h4_dt05 | steady | T min | K |  | 293.15 | 293.15 | 5.68e-14 | 1.94e-16 | 0 |
| p2_h4_dt05 | steady | heat flow cold | W |  | 15.4908568 | 15.4908232 | 3.36e-05 | 2.17e-06 | 1.8e-05 |
| p2_h4_dt05 | steady | heat flow top | W |  | 4.50914321 | 4.50917677 | -3.36e-05 | -7.44e-06 | -1.8e-05 |
| p2_h4_dt05 | steady | heat flow joint from copper into steel | W |  | 19.2360649 | 19.2360466 | 1.83e-05 | 9.50e-07 | 8.2e-06 |
| p2_h4_dt05 | steady | heat flow joint from copper into steel (COMSOL: h_c times the jump) | W |  | 19.2360649 | 19.2360466 | 1.83e-05 | 9.50e-07 | 8.2e-06 |
| p2_h4_dt05 | steady | heat flow joint from steel into copper | W |  | -19.2360649 | -19.2360466 | -1.83e-05 | -9.50e-07 | -8.2e-06 |
| p2_h4_dt05 | warm_up | heat flow cold | W | 299.75 | 8.63069184 | 8.6311498 | -0.000458 | -5.31e-05 | -0.0001 |
| p2_h4_dt05 | warm_up | heat flow top | W | 299.75 | 2.9515108 | 2.95165953 | -0.000149 | -5.04e-05 | -4.2e-05 |
| p2_h4_dt05 | warm_up | heat flow joint from copper into steel | W | 299.75 | 18.4549092 | 18.4549813 | -7.22e-05 | -3.91e-06 | -1.4e-05 |
| p2_h4_dt05 | warm_up | heat flow joint from copper into steel (COMSOL: h_c times the jump) | W | 299.75 | 18.4549092 | 18.4549793 | -7.01e-05 | -3.80e-06 | -1.4e-05 |
| p2_h4_dt05 | warm_up | heat flow joint from steel into copper | W | 299.75 | -18.4549092 | -18.4549813 | 7.22e-05 | 3.91e-06 | 1.4e-05 |
| p2_h4_dt05 | steady | heat flow cold + top | W |  | 20 | 20 | 1.57e-11 | 7.83e-13 |  |
| p2_h4_dt05 | steady | T copper_face - T steel_face | K |  | 11.2013699 | 11.2036272 | -0.00226 | -2.01e-04 | -0.00098 |
| p2_h4_dt05 | steady | T copper_centre | K |  | 369.763845 | 369.76562 | -0.00178 | -4.80e-06 | -0.00085 |
| p2_h4_dt05 | steady | T copper_corner | K |  | 368.022047 | 368.023995 | -0.00195 | -5.29e-06 | -0.00089 |
| p2_h4_dt05 | steady | T steel_corner | K |  | 353.783916 | 353.747769 | 0.0361 | 1.02e-04 | -0.013 |
| p2_h4_dt05 | steady | T plate_middle | K |  | 321.424211 | 321.424612 | -0.000401 | -1.25e-06 | 5.4e-05 |
| p2_h4_dt05 | steady | T copper_face | K |  | 368.803136 | 368.804509 | -0.00137 | -3.72e-06 | -0.00076 |
| p2_h4_dt05 | steady | T steel_face | K |  | 357.601766 | 357.600882 | 0.000884 | 2.47e-06 | 0.00022 |
| p2_h4_dt05 | warm_up | T copper_face - T steel_face | K | 30 | 7.65308288 | 7.65533494 | -0.00225 | -2.94e-04 | -0.00028 |
| p2_h4_dt05 | warm_up | T copper_face - T steel_face | K | 60 | 8.78366529 | 8.78542629 | -0.00176 | -2.00e-04 | -0.00023 |
| p2_h4_dt05 | warm_up | T copper_face - T steel_face | K | 90 | 9.27480407 | 9.276515 | -0.00171 | -1.84e-04 | -0.00033 |
| p2_h4_dt05 | warm_up | T copper_face - T steel_face | K | 120 | 9.57093059 | 9.57269675 | -0.00177 | -1.84e-04 | -0.00046 |
| p2_h4_dt05 | warm_up | T copper_face - T steel_face | K | 150 | 9.781442 | 9.78329227 | -0.00185 | -1.89e-04 | -0.00052 |
| p2_h4_dt05 | warm_up | T copper_face - T steel_face | K | 180 | 9.94689516 | 9.94873797 | -0.00184 | -1.85e-04 | -0.00057 |
| p2_h4_dt05 | warm_up | T copper_face - T steel_face | K | 210 | 10.0850555 | 10.0868877 | -0.00183 | -1.82e-04 | -0.0006 |
| p2_h4_dt05 | warm_up | T copper_face - T steel_face | K | 240 | 10.2044231 | 10.2062798 | -0.00186 | -1.82e-04 | -0.00064 |
| p2_h4_dt05 | warm_up | T copper_face - T steel_face | K | 270 | 10.3094367 | 10.3113444 | -0.00191 | -1.85e-04 | -0.0007 |
| p2_h4_dt05 | warm_up | T copper_face - T steel_face | K | 300 | 10.4026837 | 10.4046287 | -0.00195 | -1.87e-04 | -0.00073 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 30 | 313.463105 | 313.466506 | -0.0034 | -1.08e-05 | -0.00041 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 30 | 312.171247 | 312.174701 | -0.00345 | -1.11e-05 | -0.00047 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 30 | 301.838574 | 301.807218 | 0.0314 | 1.04e-04 | -0.0099 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 30 | 293.479271 | 293.479317 | -4.61e-05 | -1.57e-07 | 9.5e-06 |
| p2_h4_dt05 | warm_up | T copper_face | K | 30 | 312.814059 | 312.81721 | -0.00315 | -1.01e-05 | -0.0004 |
| p2_h4_dt05 | warm_up | T steel_face | K | 30 | 305.160976 | 305.161875 | -0.000899 | -2.95e-06 | -0.00012 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 60 | 321.815841 | 321.818951 | -0.00311 | -9.66e-06 | -0.00041 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 60 | 320.332965 | 320.336187 | -0.00322 | -1.01e-05 | -0.00047 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 60 | 308.370798 | 308.336968 | 0.0338 | 1.10e-04 | -0.011 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 60 | 295.043327 | 295.043202 | 0.000125 | 4.25e-07 | 3.4e-06 |
| p2_h4_dt05 | warm_up | T copper_face | K | 60 | 321.066399 | 321.069254 | -0.00285 | -8.89e-06 | -0.00039 |
| p2_h4_dt05 | warm_up | T steel_face | K | 60 | 312.282734 | 312.283827 | -0.00109 | -3.50e-06 | -0.00015 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 90 | 327.573492 | 327.576265 | -0.00277 | -8.47e-06 | -0.00048 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 90 | 326.026386 | 326.029308 | -0.00292 | -8.96e-06 | -0.00054 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 90 | 313.505438 | 313.470974 | 0.0345 | 1.10e-04 | -0.011 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 90 | 297.188984 | 297.188724 | 0.00026 | 8.76e-07 | 2.8e-05 |
| p2_h4_dt05 | warm_up | T copper_face | K | 90 | 326.780783 | 326.783285 | -0.0025 | -7.66e-06 | -0.00045 |
| p2_h4_dt05 | warm_up | T steel_face | K | 90 | 317.505979 | 317.50677 | -0.000791 | -2.49e-06 | -0.00012 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 120 | 332.242258 | 332.244863 | -0.00261 | -7.84e-06 | -0.00067 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 120 | 330.662581 | 330.665355 | -0.00277 | -8.39e-06 | -0.00072 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 120 | 317.855709 | 317.821044 | 0.0347 | 1.09e-04 | -0.012 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 120 | 299.442447 | 299.442216 | 0.000231 | 7.71e-07 | 0.00012 |
| p2_h4_dt05 | warm_up | T copper_face | K | 120 | 331.423624 | 331.42594 | -0.00232 | -6.99e-06 | -0.00063 |
| p2_h4_dt05 | warm_up | T steel_face | K | 120 | 321.852693 | 321.853244 | -0.00055 | -1.71e-06 | -0.00017 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 150 | 336.253974 | 336.2567 | -0.00273 | -8.10e-06 | -0.00067 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 150 | 334.652765 | 334.655665 | -0.0029 | -8.67e-06 | -0.00072 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 150 | 321.656166 | 321.621568 | 0.0346 | 1.08e-04 | -0.012 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 150 | 301.607974 | 301.607889 | 8.56e-05 | 2.84e-07 | 0.00011 |
| p2_h4_dt05 | warm_up | T copper_face | K | 150 | 335.416965 | 335.419384 | -0.00242 | -7.21e-06 | -0.00063 |
| p2_h4_dt05 | warm_up | T steel_face | K | 150 | 325.635523 | 325.636092 | -0.00057 | -1.75e-06 | -0.00011 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 180 | 339.781436 | 339.784054 | -0.00262 | -7.70e-06 | -0.00071 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 180 | 338.163705 | 338.166508 | -0.0028 | -8.29e-06 | -0.00076 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 180 | 325.021332 | 324.986655 | 0.0347 | 1.07e-04 | -0.012 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 180 | 303.613253 | 303.613526 | -0.000273 | -8.98e-07 | 8.9e-05 |
| p2_h4_dt05 | warm_up | T copper_face | K | 180 | 338.930002 | 338.932307 | -0.00231 | -6.80e-06 | -0.00066 |
| p2_h4_dt05 | warm_up | T steel_face | K | 180 | 328.983106 | 328.983569 | -0.000463 | -1.41e-06 | -8.3e-05 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 210 | 342.914474 | 342.916977 | -0.0025 | -7.30e-06 | -0.00059 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 210 | 341.283045 | 341.28574 | -0.00269 | -7.90e-06 | -0.00064 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 210 | 328.019739 | 327.984951 | 0.0348 | 1.06e-04 | -0.012 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 210 | 305.438941 | 305.439505 | -0.000563 | -1.84e-06 | 8.3e-05 |
| p2_h4_dt05 | warm_up | T copper_face | K | 210 | 342.051001 | 342.053187 | -0.00219 | -6.39e-06 | -0.00053 |
| p2_h4_dt05 | warm_up | T steel_face | K | 210 | 331.965945 | 331.966299 | -0.000354 | -1.07e-06 | 6.4e-05 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 240 | 345.710194 | 345.712791 | -0.0026 | -7.51e-06 | -0.00062 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 240 | 344.066955 | 344.069743 | -0.00279 | -8.10e-06 | -0.00067 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 240 | 330.699351 | 330.664613 | 0.0347 | 1.05e-04 | -0.012 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 240 | 307.087777 | 307.088568 | -0.000792 | -2.58e-06 | 8.2e-05 |
| p2_h4_dt05 | warm_up | T copper_face | K | 240 | 344.836322 | 344.838594 | -0.00227 | -6.59e-06 | -0.00056 |
| p2_h4_dt05 | warm_up | T steel_face | K | 240 | 334.631899 | 334.632314 | -0.000415 | -1.24e-06 | 7.9e-05 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 270 | 348.210478 | 348.21347 | -0.00299 | -8.59e-06 | -0.00097 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 270 | 346.556854 | 346.560035 | -0.00318 | -9.18e-06 | -0.001 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 270 | 333.097538 | 333.063127 | 0.0344 | 1.03e-04 | -0.012 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 270 | 308.571082 | 308.572177 | -0.00109 | -3.55e-06 | -7.5e-05 |
| p2_h4_dt05 | warm_up | T copper_face | K | 270 | 347.327457 | 347.330116 | -0.00266 | -7.65e-06 | -0.00091 |
| p2_h4_dt05 | warm_up | T steel_face | K | 270 | 337.01802 | 337.018772 | -0.000751 | -2.23e-06 | -0.00021 |
| p2_h4_dt05 | warm_up | T copper_centre | K | 300 | 350.448965 | 350.452163 | -0.0032 | -9.13e-06 | -0.0011 |
| p2_h4_dt05 | warm_up | T copper_corner | K | 300 | 348.786122 | 348.789508 | -0.00339 | -9.71e-06 | -0.0012 |
| p2_h4_dt05 | warm_up | T steel_corner | K | 300 | 335.245381 | 335.211122 | 0.0343 | 1.02e-04 | -0.012 |
| p2_h4_dt05 | warm_up | T plate_middle | K | 300 | 309.902926 | 309.904213 | -0.00129 | -4.15e-06 | -0.00017 |
| p2_h4_dt05 | warm_up | T copper_face | K | 300 | 349.557822 | 349.56068 | -0.00286 | -8.18e-06 | -0.0011 |
| p2_h4_dt05 | warm_up | T steel_face | K | 300 | 339.155138 | 339.156051 | -0.000913 | -2.69e-06 | -0.00032 |
