// Transient reference for the "radiant_oven_comsol" validation case (Omphys, ADR 0022 test 13):
// the oven of RadiantOven.java warming up from 20 degC for two hours, built and solved with the
// COMSOL Java API in batch mode, so that it can be regenerated without the GUI.
//
// Build and run (Windows, COMSOL 6.4; from this folder, which must hold results/):
//   comsolcompile RadiantOvenTransient.java
//   comsolbatch -inputfile RadiantOvenTransient.class -nosave
// The CSV table goes to ./results/transient.csv.
//
// Problem (SI units; 2D planar, per metre of depth): the model of
// examples/thermal/radiant_oven/warm_up.yaml. Geometry, conductivities, source, emissivities
// and convection as in RadiantOven.java; density and heat capacity firebrick 2000 kg/m^3 and
// 1000 J/(kg K), steel 7850 and 475, ceramic 2400 and 900. Everything starts at 293.15 K and
// the heater is on from t = 0; time-dependent study 0 to 7200 s (BDF, steps forced to the
// output times), quadratic elements. Runs: the three meshes of RadiantOven.java (hmax 10, 5,
// 2.5 mm) with relative tolerance 1e-6, then the 2.5 mm mesh again with 1e-4 (the time
// error). Outputs every 900 s, plus 7185 s and 7192.5 s: Omphys's Crank-Nicolson reports
// the boundary flows as the mean over the last step, at its middle (steps of 30 and 15 s).

import com.comsol.model.Model;
import com.comsol.model.util.ModelUtil;

public class RadiantOvenTransient {

  static final double E = 1e-4;
  static final double[] HMAX = {0.01, 0.005, 0.0025, 0.0025};
  static final double[] RTOL = {1e-6, 1e-6, 1e-6, 1e-4};
  static final String TIMES = "range(0,900,6300) 7185 7192.5 7200";
  static final double[] TIME_VALUES = {0, 900, 1800, 2700, 3600, 4500, 5400, 6300, 7185,
    7192.5, 7200};

  public static Model run() {
    Model model = ModelUtil.create("RadiantOvenTransient");
    model.component().create("comp1", true);
    model.component("comp1").geom().create("geom1", 2);
    var geom = model.component("comp1").geom("geom1");
    rect(geom, "outer", -0.22, -0.22, 0.44, 0.44);
    rect(geom, "inner", -0.2, -0.2, 0.4, 0.4);
    geom.create("walls", "Difference");
    geom.feature("walls").selection("input").set("outer");
    geom.feature("walls").selection("input2").set("inner");
    rect(geom, "heater", -0.1, 0.12, 0.2, 0.02);
    rect(geom, "load", -0.08, -0.15, 0.16, 0.06);
    box(geom, "dom_heater", 2, -0.1 - E, 0.1 + E, 0.12 - E, 0.14 + E);
    box(geom, "dom_load", 2, -0.08 - E, 0.08 + E, -0.15 - E, -0.09 + E);
    box(geom, "b_heater", 1, -0.1 - E, 0.1 + E, 0.12 - E, 0.14 + E);
    box(geom, "b_load", 1, -0.08 - E, 0.08 + E, -0.15 - E, -0.09 + E);
    box(geom, "b_wall_top", 1, -0.2 - E, 0.2 + E, 0.2 - E, 0.2 + E);
    box(geom, "b_wall_bottom", 1, -0.2 - E, 0.2 + E, -0.2 - E, -0.2 + E);
    box(geom, "b_wall_left", 1, -0.2 - E, -0.2 + E, -0.2 - E, 0.2 + E);
    box(geom, "b_wall_right", 1, 0.2 - E, 0.2 + E, -0.2 - E, 0.2 + E);
    box(geom, "b_out_top", 1, -0.22 - E, 0.22 + E, 0.22 - E, 0.22 + E);
    box(geom, "b_out_bottom", 1, -0.22 - E, 0.22 + E, -0.22 - E, -0.22 + E);
    box(geom, "b_out_left", 1, -0.22 - E, -0.22 + E, -0.22 - E, 0.22 + E);
    box(geom, "b_out_right", 1, 0.22 - E, 0.22 + E, -0.22 - E, 0.22 + E);
    union(geom, "b_walls", new String[] {"b_wall_top", "b_wall_bottom", "b_wall_left",
      "b_wall_right"});
    union(geom, "b_rad", new String[] {"b_heater", "b_load", "b_walls"});
    union(geom, "b_outside", new String[] {"b_out_top", "b_out_bottom", "b_out_left",
      "b_out_right"});
    geom.run();

    var materials = model.component("comp1").material();
    materials.create("brick", "Common");
    material(model, "brick", "0.5", "2000", "1000");
    model.component("comp1").material("brick").selection().all();
    materials.create("steel", "Common");
    material(model, "steel", "20", "7850", "475");
    model.component("comp1").material("steel").selection().named("geom1_dom_heater");
    materials.create("ceramic", "Common");
    material(model, "ceramic", "1.5", "2400", "900");
    model.component("comp1").material("ceramic").selection().named("geom1_dom_load");

    var ht = model.component("comp1").physics().create("ht", "HeatTransfer", "geom1");
    ht.feature("init1").set("Tinit", "293.15[K]");
    ht.create("source", "HeatSource", 2);
    ht.feature("source").selection().named("geom1_dom_heater");
    ht.feature("source").set("Q0", "5e5[W/m^3]");
    ht.create("air", "HeatFluxBoundary", 1);
    ht.feature("air").selection().named("geom1_b_outside");
    ht.feature("air").set("HeatFluxType", "ConvectiveHeatFlux");
    ht.feature("air").set("h", "10[W/(m^2*K)]");
    ht.feature("air").set("Text", "20[degC]");

    var rad = model.component("comp1").physics().create("rad", "SurfaceToSurfaceRadiation",
        "geom1");
    rad.selection().named("geom1_b_rad");
    surface(model, "s_walls", "geom1_b_walls", 0.6);  // dsurf1 (default) is overridden
    surface(model, "s_heater", "geom1_b_heater", 0.85);
    surface(model, "s_load", "geom1_b_load", 0.7);
    model.component("comp1").multiphysics().create("htrad1",
        "HeatTransferWithSurfaceToSurfaceRadiation", 1);
    model.component("comp1").multiphysics("htrad1").set("Heat_physics", "ht");
    model.component("comp1").multiphysics("htrad1").set("Rad_physics", "rad");
    model.component("comp1").multiphysics("htrad1").selection().all();

    model.component("comp1").mesh().create("mesh1");
    model.component("comp1").mesh("mesh1").create("ftri1", "FreeTri");
    model.component("comp1").mesh("mesh1").feature("ftri1").create("size1", "Size");

    model.study().create("std1");
    model.study("std1").create("time", "Transient");
    model.study("std1").feature("time").set("tlist", TIMES);
    model.study("std1").createAutoSequences("all");
    model.sol("sol1").feature("t1").set("tstepsbdf", "strict");

    double[][] points = {
      {0.0, 0.0, 0.0, 0.0, 0.0, 0.21},
      {0.13, -0.12, -0.09, -0.15, 0.21, 0.0}
    };
    String[] boundaries = {"b_heater", "b_load", "b_wall_top", "b_wall_bottom", "b_wall_left",
      "b_wall_right", "b_out_top", "b_out_bottom", "b_out_left", "b_out_right"};
    String[] fixed = {"mesh", "dofs", "rtol", "time_s", "T_heater_centre_K", "T_load_centre_K",
      "T_load_top_K", "T_load_bottom_K", "T_wall_top_mid_K", "T_wall_right_mid_K"};
    String[] headers = new String[fixed.length + boundaries.length];
    System.arraycopy(fixed, 0, headers, 0, fixed.length);
    for (int b = 0; b < boundaries.length; b++) {
      headers[fixed.length + b] = "flux_" + boundaries[b] + "_W_per_m";
    }
    var table = table(model, "transient", headers);
    for (int m = 0; m < HMAX.length; m++) {
      var size = model.component("comp1").mesh("mesh1").feature("ftri1").feature("size1");
      size.set("custom", true);
      size.set("hmaxactive", true);
      size.set("hmax", HMAX[m]);
      model.component("comp1").mesh("mesh1").run();
      model.sol("sol1").feature("t1").set("rtol", RTOL[m]);
      model.study("std1").run();
      int dofs = model.sol("sol1").getU().length;
      double[][][] pv = interp(model, points);
      double[][] flows = new double[boundaries.length][];
      for (int b = 0; b < boundaries.length; b++) {
        flows[b] = line(model, "geom1_" + boundaries[b]);
      }
      for (int k = 0; k < pv[0].length; k++) {
        double[] row = new double[headers.length];
        row[0] = m;
        row[1] = dofs;
        row[2] = RTOL[m];
        row[3] = TIME_VALUES[k];
        for (int i = 0; i < 6; i++) {
          row[4 + i] = pv[0][k][i];
        }
        for (int b = 0; b < boundaries.length; b++) {
          row[fixed.length + b] = flows[b][k];
        }
        table.addRow(row);
      }
    }
    model.result().table("transient").save("results/transient.csv", true);
    return model;
  }

  static void rect(com.comsol.model.GeomSequence geom, String tag, double x, double y,
      double w, double h) {
    geom.create(tag, "Rectangle");
    geom.feature(tag).set("pos", new double[] {x, y});
    geom.feature(tag).set("size", new double[] {w, h});
  }

  static void box(com.comsol.model.GeomSequence geom, String tag, int dim, double x0,
      double x1, double y0, double y1) {
    geom.create(tag, "BoxSelection");
    geom.feature(tag).set("entitydim", dim);
    geom.feature(tag).set("xmin", x0);
    geom.feature(tag).set("xmax", x1);
    geom.feature(tag).set("ymin", y0);
    geom.feature(tag).set("ymax", y1);
    geom.feature(tag).set("condition", "inside");
  }

  static void union(com.comsol.model.GeomSequence geom, String tag, String[] inputs) {
    geom.create(tag, "UnionSelection");
    geom.feature(tag).set("entitydim", 1);
    geom.feature(tag).set("input", inputs);
  }

  static void material(Model model, String tag, String k, String rho, String cp) {
    var def = model.component("comp1").material(tag).propertyGroup("def");
    def.set("thermalconductivity", new String[] {k});
    def.set("density", new String[] {rho});
    def.set("heatcapacity", new String[] {cp});
  }

  static void surface(Model model, String tag, String selection, double eps) {
    var rad = model.component("comp1").physics("rad");
    rad.create(tag, "DiffuseSurface", 1);
    rad.feature(tag).selection().named(selection);
    rad.feature(tag).set("epsilon_rad_mat", "userdef");
    rad.feature(tag).set("epsilon_rad", eps);
    rad.feature(tag).set("Tamb", "293.15[K]");
  }

  // Temperature at the points, every output time: [0][time][point].
  static double[][][] interp(Model model, double[][] coords) {
    String tag = "interp";
    if (!java.util.Arrays.asList(model.result().numerical().tags()).contains(tag)) {
      model.result().numerical().create(tag, "Interp");
    }
    var f = model.result().numerical(tag);
    f.set("data", "dset1");
    f.set("expr", new String[] {"T"});
    f.set("unit", new String[] {"K"});
    f.setInterpolationCoordinates(coords);
    return f.getData();
  }

  // Total normal heat flux through a boundary selection, every output time.
  static double[] line(Model model, String selection) {
    String tag = "flux_" + selection;
    if (!java.util.Arrays.asList(model.result().numerical().tags()).contains(tag)) {
      model.result().numerical().create(tag, "IntLine");
    }
    var f = model.result().numerical(tag);
    f.set("data", "dset1");
    f.selection().named(selection);
    f.set("expr", new String[] {"ht.ntflux"});
    f.set("unit", new String[] {"W/m"});
    return f.getReal()[0];
  }

  static com.comsol.model.TableFeature table(Model model, String tag, String[] headers) {
    model.result().table().create(tag, "Table");
    model.result().table(tag).setColumnHeaders(headers);
    return model.result().table(tag);
  }

  public static void main(String[] args) {
    run();
  }
}
