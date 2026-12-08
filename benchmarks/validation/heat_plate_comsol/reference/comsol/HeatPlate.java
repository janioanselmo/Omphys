// Reference solution for the "heat_plate_comsol" validation case (Omphys), built and solved
// with the COMSOL Java API in batch mode, so that it can be regenerated without the GUI.
//
// Build and run (Windows, COMSOL 6.4; see README.md of the case):
//   cd benchmarks/validation/heat_plate_comsol/reference/comsol
//   comsolcompile HeatPlate.java
//   comsolbatch -inputfile HeatPlate.class -outputfile heat_plate.mph
// The CSV tables go to ./results.
//
// Problem (SI units throughout):
//   steel plate  [0, 0.1] x [0, 0.05] x [0, 0.01] m, with a copper block [0, 0.02]^2 x [0, 0.01] m
//   in one corner (the two form one conforming body: steel is the plate minus the block);
//   copper heat source 5e6 W/m^3 (20 W); face x = 0.1 m at 20 degC; top face z = 0.01 m
//   convection h = 25 W/(m^2 K) to 20 degC; other faces insulated; constant properties.
//   Stationary study, and a transient one over 0-300 s from 20 degC, output every 30 s
//   (BDF, relative tolerance 1e-6).
//   Quadratic Lagrange elements (COMSOL's default for heat transfer), four meshes.

import com.comsol.model.Model;
import com.comsol.model.util.ModelUtil;


public class HeatPlate {

  static final double LX = 0.1, LY = 0.05, LZ = 0.01, CU = 0.02, EPS = 1e-5;
  // Mesh index 0..3 = COMSOL automatic sizes Normal, Fine, Finer, Extra fine.
  static final int[] AUTO_SIZE = {5, 4, 3, 2};

  public static Model run() {
    Model model = ModelUtil.create("HeatPlate");
    model.component().create("comp1", true);
    model.component("comp1").geom().create("geom1", 3);
    var geom = model.component("comp1").geom("geom1");
    geom.create("plate", "Block");
    geom.feature("plate").set("size", new double[] {LX, LY, LZ});
    geom.create("copper", "Block");
    geom.feature("copper").set("size", new double[] {CU, CU, LZ});
    box(geom, "sel_copper", 3, -EPS, CU + EPS, -EPS, CU + EPS, -EPS, LZ + EPS);
    box(geom, "sel_cold", 2, LX - EPS, LX + EPS, -EPS, LY + EPS, -EPS, LZ + EPS);
    box(geom, "sel_top", 2, -EPS, LX + EPS, -EPS, LY + EPS, LZ - EPS, LZ + EPS);
    geom.run();

    var materials = model.component("comp1").material();
    materials.create("steel", "Common");
    material(model, "steel", "44.5", "7850", "475");
    model.component("comp1").material("steel").selection().all();
    materials.create("cu", "Common");
    material(model, "cu", "400", "8960", "385");
    model.component("comp1").material("cu").selection().named("geom1_sel_copper");

    var ht = model.component("comp1").physics().create("ht", "HeatTransfer", "geom1");
    ht.feature("init1").set("Tinit", "20[degC]");
    ht.create("source", "HeatSource", 3);
    ht.feature("source").selection().named("geom1_sel_copper");
    ht.feature("source").set("Q0", "5e6[W/m^3]");
    ht.create("cold", "TemperatureBoundary", 2);
    ht.feature("cold").selection().named("geom1_sel_cold");
    ht.feature("cold").set("T0", "20[degC]");
    ht.create("top", "HeatFluxBoundary", 2);
    ht.feature("top").selection().named("geom1_sel_top");
    ht.feature("top").set("HeatFluxType", "ConvectiveHeatFlux");
    ht.feature("top").set("h", "25[W/(m^2*K)]");
    ht.feature("top").set("Text", "20[degC]");

    model.component("comp1").mesh().create("mesh1");

    model.study().create("std1");
    model.study("std1").create("stat", "Stationary");
    model.study().create("std2");
    model.study("std2").create("time", "Transient");
    model.study("std2").feature("time").set("tlist", "range(0,30,300)");
    // The reference must carry no time error worth comparing: tight relative tolerance (the
    // default is 1e-2) and steps that land on the output times.
    model.study("std1").createAutoSequences("all");
    model.study("std2").createAutoSequences("all");
    model.sol("sol2").feature("t1").set("rtol", 1e-6);
    model.sol("sol2").feature("t1").set("tstepsbdf", "strict");

    double[][] points = {
      {0.01, 0.06, 0.09, 0.05}, // x: copper centre, plate middle, near the cold face, top
      {0.01, 0.025, 0.025, 0.04},
      {0.005, 0.005, 0.005, 0.01}
    };
    String[] pointNames = {"copper_centre", "plate_middle", "near_cold_face", "top_far"};
    int nLine = 101;
    double[][] line = new double[3][nLine];
    for (int i = 0; i < nLine; i++) {
      line[0][i] = LX * i / (nLine - 1);
      line[1][i] = 0.01;
      line[2][i] = 0.005;
    }

    // COMSOL's default security settings forbid reading environment variables and writing
    // files from Java; the numbers go into COMSOL tables, saved with COMSOL's own table export
    // to ./results (run comsolbatch from this folder; the folder must exist).
    String[] tq = {"mesh", "time_s", "T_copper_centre_K", "T_plate_middle_K",
      "T_near_cold_face_K", "T_top_far_K", "heat_flow_cold_W", "heat_flow_top_W"};
    var meshes = table(model, "meshes", new String[] {"mesh", "auto_size", "elements", "dofs"});
    var stat = table(model, "stationary", new String[] {"mesh", "T_copper_centre_K",
      "T_plate_middle_K", "T_near_cold_face_K", "T_top_far_K", "T_max_K", "T_min_K",
      "heat_flow_cold_W", "heat_flow_top_W", "source_total_W"});
    var trans = table(model, "transient", tq);
    var cut = table(model, "cutline", new String[] {"mesh", "x_m", "T_K"});
    for (int m = 0; m < AUTO_SIZE.length; m++) {
      model.component("comp1").mesh("mesh1").autoMeshSize(AUTO_SIZE[m]);
      model.component("comp1").mesh("mesh1").run();
      model.study("std1").run();
      model.study("std2").run();
      int elements = model.component("comp1").mesh("mesh1").getNumElem();
      int dofs = model.sol("sol1").getU().length;
      meshes.addRow(new double[] {m, AUTO_SIZE[m], elements, dofs});

      double[][][] pv = interp(model, "dset1", points);
      double[][][] lv = interp(model, "dset1", line);
      for (int i = 0; i < nLine; i++) {
        cut.addRow(new double[] {m, line[0][i], lv[0][0][i]});
      }
      stat.addRow(new double[] {m, pv[0][0][0], pv[0][0][1], pv[0][0][2], pv[0][0][3],
        volume(model, "MaxVolume", "dset1", "T", "K")[0],
        volume(model, "MinVolume", "dset1", "T", "K")[0],
        surface(model, "dset1", "geom1_sel_cold")[0],
        surface(model, "dset1", "geom1_sel_top")[0],
        volume(model, "IntVolume", "dset1", "ht.Q", "W")[0]});

      double[][][] tv = interp(model, "dset2", points);
      double[] cold = surface(model, "dset2", "geom1_sel_cold");
      double[] top = surface(model, "dset2", "geom1_sel_top");
      for (int k = 0; k < tv[0].length; k++) {
        trans.addRow(new double[] {m, 30.0 * k, tv[0][k][0], tv[0][k][1], tv[0][k][2],
          tv[0][k][3], cold[k], top[k]});
      }
    }
    for (String name : new String[] {"meshes", "stationary", "transient", "cutline"}) {
      model.result().table(name).save("results/" + name + ".csv", true);
    }
    return model;
  }

  static void box(com.comsol.model.GeomSequence geom, String tag, int dim, double x0, double x1, double y0, double y1,
      double z0, double z1) {
    geom.create(tag, "BoxSelection");
    geom.feature(tag).set("entitydim", dim);
    geom.feature(tag).set("xmin", x0);
    geom.feature(tag).set("xmax", x1);
    geom.feature(tag).set("ymin", y0);
    geom.feature(tag).set("ymax", y1);
    geom.feature(tag).set("zmin", z0);
    geom.feature(tag).set("zmax", z1);
    geom.feature(tag).set("condition", "inside");
  }

  static void material(Model model, String tag, String k, String rho, String cp) {
    var def = model.component("comp1").material(tag).propertyGroup("def");
    def.set("thermalconductivity", new String[] {k});
    def.set("density", new String[] {rho});
    def.set("heatcapacity", new String[] {cp});
  }

  static double[][][] interp(Model model, String data, double[][] coords) {
    String tag = "interp_" + data;
    if (!java.util.Arrays.asList(model.result().numerical().tags()).contains(tag)) {
      model.result().numerical().create(tag, "Interp");
    }
    var f = model.result().numerical(tag);
    f.set("data", data);
    f.set("expr", new String[] {"T"});
    f.set("unit", new String[] {"K"});
    f.setInterpolationCoordinates(coords);
    return f.getData();
  }

  static double[] surface(Model model, String data, String selection) {
    String tag = "flux_" + data + "_" + selection;
    if (!java.util.Arrays.asList(model.result().numerical().tags()).contains(tag)) {
      model.result().numerical().create(tag, "IntSurface");
    }
    var f = model.result().numerical(tag);
    f.set("data", data);
    f.selection().named(selection);
    f.set("expr", new String[] {"ht.ntflux"});
    f.set("unit", new String[] {"W"});
    return f.getReal()[0];
  }

  static double[] volume(Model model, String type, String data, String expr, String unit) {
    String tag = type + "_" + data + "_" + expr.replace('.', '_');
    if (!java.util.Arrays.asList(model.result().numerical().tags()).contains(tag)) {
      model.result().numerical().create(tag, type);
    }
    var f = model.result().numerical(tag);
    f.set("data", data);
    f.selection().all();
    f.set("expr", new String[] {expr});
    f.set("unit", new String[] {unit});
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
