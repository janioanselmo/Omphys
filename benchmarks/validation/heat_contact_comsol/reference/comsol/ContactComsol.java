// Reference solution for the "heat_contact_comsol" validation case (Omphys), built and
// solved with the COMSOL Java API in batch mode, so that it can be regenerated without the GUI.
//
// Build and run (Windows, COMSOL 6.4; see README.md of the case):
//   cd benchmarks/validation/heat_contact_comsol/reference/comsol
//   comsolcompile ContactComsol.java
//   comsolbatch -inputfile ContactComsol.class -outputfile heat_contact.mph
// The CSV tables go to ./results.
//
// Problem: the one of heat_interface_comsol (SI units throughout), with a thermal contact
// resistance R_c = 2e-4 m^2 K/W on the faces shared by copper and steel:
//   steel plate  [0, 0.1] x [0, 0.05] x [0, 0.01] m, with a copper block [0, 0.02]^2 x [0, 0.01] m
//   in one corner (the two form one conforming body: steel is the plate minus the block);
//   copper heat source 5e6 W/m^3 (20 W); face x = 0.1 m at 20 degC; top face z = 0.01 m
//   convection h = 25 W/(m^2 K) to 20 degC; other faces insulated; constant properties.
//   On the two faces x = 0.02 m and y = 0.02 m of the block, COMSOL's "Thermal Contact"
//   (ThermalContact, constriction conductance, user defined h_c = 1/R_c = 5000 W/(m^2 K), no
//   gap or radiative conductance): -n.q_cu = -n.q_st = h_c (T_cu - T_st), T jumps.
//   Stationary study, and a transient one over 0-300 s from 20 degC (BDF, relative tolerance
//   1e-6, steps forced to the output times), output every 30 s and at 299.5 s and 299.75 s,
//   the instants at which Omphys reports its Crank-Nicolson flows (mid last step, dt 1 s and
//   0.5 s). Quadratic Lagrange elements (COMSOL's default for heat transfer), five meshes.
//
// The heat flow from the copper into the steel through the contact, three ways:
//   - from the temperature jump, the definition of the contact flow (and Omphys' one):
//     integral of h_c (T_cu - T_st) over the two faces, T_cu and T_st picked point by point
//     by the side's conductivity (up() / down());
//   - on each side, the surface integral of the conductive flux of that side's material
//     (up() / down() of ht.dflux), along +x on the face x = 0.02 m and +y on y = 0.02 m;
//   - from the energy balance of the copper: source - heat leaving through the copper's top
//     face (convective, so it depends on T only, not on its gradient) - heat stored in the
//     copper (transient, integral of rho c_p dT/dt, written d(T,t)). The other copper faces are
//     insulated.
// Also the mean jump T_cu - T_st over the two faces (K).

import com.comsol.model.Model;
import com.comsol.model.util.ModelUtil;


public class ContactComsol {

  static final double LX = 0.1, LY = 0.05, LZ = 0.01, CU = 0.02, EPS = 1e-5;
  // Contact conductance h_c = 1 / R_c, R_c = 2e-4 m^2 K/W; the joint's area is 2 CU LZ.
  static final String HC = "5000[W/(m^2*K)]";
  static final double JOINT_AREA = 2 * CU * LZ;
  // Mesh index 0..4 = COMSOL automatic sizes Normal, Fine, Finer, Extra fine, Extremely fine.
  static final int[] AUTO_SIZE = {5, 4, 3, 2, 1};
  static final String TIMES = "range(0,30,270) 299.5 299.75 300";
  static final double[] TIME_VALUES = {0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 299.5,
    299.75, 300};

  public static Model run() {
    Model model = ModelUtil.create("ContactComsol");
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
    box(geom, "sel_top_cu", 2, -EPS, CU + EPS, -EPS, CU + EPS, LZ - EPS, LZ + EPS);
    box(geom, "sel_joint_x", 2, CU - EPS, CU + EPS, -EPS, CU + EPS, -EPS, LZ + EPS);
    box(geom, "sel_joint_y", 2, -EPS, CU + EPS, CU - EPS, CU + EPS, -EPS, LZ + EPS);
    geom.create("sel_joint", "UnionSelection");
    geom.feature("sel_joint").set("entitydim", 2);
    geom.feature("sel_joint").set("input", new String[] {"sel_joint_x", "sel_joint_y"});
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
    // Thermal Contact on the joint: constriction conductance only, user defined, h_c = 1/R_c.
    ht.create("contact", "ThermalContact", 2);
    ht.feature("contact").selection().named("geom1_sel_joint");
    ht.feature("contact").set("ContactModel", "ConstrictionConductance");
    ht.feature("contact").set("hcType", "UserDef");
    ht.feature("contact").set("hconstr", HC);
    ht.feature("contact").set("hgType", "UserDef");
    ht.feature("contact").set("hgap", "0");
    ht.feature("contact").set("hrType", "UserDef");
    ht.feature("contact").set("hrad", "0");

    model.component("comp1").mesh().create("mesh1");

    model.study().create("std1");
    model.study("std1").create("stat", "Stationary");
    model.study().create("std2");
    model.study("std2").create("time", "Transient");
    model.study("std2").feature("time").set("tlist", TIMES);
    model.study("std1").createAutoSequences("all");
    model.study("std2").createAutoSequences("all");
    model.sol("sol2").feature("t1").set("rtol", 1e-6);
    model.sol("sol2").feature("t1").set("tstepsbdf", "strict");
    // A direct linear solver on every mesh: COMSOL's default for large 3D models is an
    // iterative one (relative tolerance 1e-3), whose error showed in the boundary flows of
    // the finest mesh (sum of the outer flows 20.0104 W for a 20 W source).
    direct(model, "sol1", "s1");
    direct(model, "sol2", "t1");

    // copper centre, copper corner, steel corner, plate middle, then 0.5 mm on each side of
    // the middle of the face x = 0.02 m (copper face, steel face).
    double[][] points = {
      {0.01, 0.019, 0.021, 0.06, 0.0195, 0.0205},
      {0.01, 0.019, 0.021, 0.025, 0.01, 0.01},
      {0.005, 0.005, 0.005, 0.005, 0.005, 0.005}
    };
    int nLine = 81; // the diagonal (0, 0, 5 mm) to (40, 40, 5 mm), 0.5 mm steps in x and y
    double[][] line = new double[3][nLine];
    for (int i = 0; i < nLine; i++) {
      line[0][i] = 0.04 * i / (nLine - 1);
      line[1][i] = 0.04 * i / (nLine - 1);
      line[2][i] = 0.005;
    }

    // COMSOL's default security settings forbid reading environment variables and writing
    // files from Java; the numbers go into COMSOL tables, saved with COMSOL's own table export
    // to ./results (run comsolbatch from this folder; the folder must exist).
    String[] flows = {"heat_flow_cold_W", "heat_flow_top_W", "heat_flow_top_copper_W",
      "joint_copper_side_W", "joint_steel_side_W", "joint_balance_W", "joint_contact_W",
      "joint_jump_mean_K"};
    var meshes = table(model, "meshes", new String[] {"mesh", "auto_size", "elements", "dofs"});
    var stat = table(model, "stationary", concat(new String[] {"mesh", "T_copper_centre_K",
      "T_copper_corner_K", "T_steel_corner_K", "T_plate_middle_K", "T_copper_face_K",
      "T_steel_face_K", "T_max_K", "T_min_K", "source_total_W"}, flows));
    var trans = table(model, "transient", concat(new String[] {"mesh", "time_s",
      "T_copper_centre_K", "T_copper_corner_K", "T_steel_corner_K", "T_plate_middle_K",
      "T_copper_face_K", "T_steel_face_K", "stored_copper_W"}, flows));
    var cut = table(model, "diagonal", new String[] {"mesh", "x_m", "y_m", "T_K"});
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
        cut.addRow(new double[] {m, line[0][i], line[1][i], lv[0][0][i]});
      }
      double source = volume(model, "IntVolume", "dset1", "ht.Q", "W", null)[0];
      double[] f = flows(model, "dset1", source);
      stat.addRow(concat(new double[] {m, pv[0][0][0], pv[0][0][1], pv[0][0][2], pv[0][0][3],
        pv[0][0][4], pv[0][0][5], volume(model, "MaxVolume", "dset1", "T", "K", null)[0],
        volume(model, "MinVolume", "dset1", "T", "K", null)[0], source}, f));

      double[][][] tv = interp(model, "dset2", points);
      double[] stored = volume(model, "IntVolume", "dset2",
        "8960[kg/m^3]*385[J/(kg*K)]*d(T,t)", "W", "geom1_sel_copper");
      double[] ft = flowsTransient(model, source, stored);
      int n = TIME_VALUES.length;
      for (int k = 0; k < tv[0].length; k++) {
        double[] row = new double[] {m, TIME_VALUES[k], tv[0][k][0], tv[0][k][1], tv[0][k][2],
          tv[0][k][3], tv[0][k][4], tv[0][k][5], stored[k]};
        double[] fk = new double[flows.length];
        for (int j = 0; j < flows.length; j++) {
          fk[j] = ft[j * n + k];
        }
        trans.addRow(concat(row, fk));
      }
    }
    for (String name : new String[] {"meshes", "stationary", "transient", "diagonal"}) {
      model.result().table(name).save("results/" + name + ".csv", true);
    }
    return model;
  }

  // cold, top, top of the copper, joint copper side, joint steel side, joint from the balance,
  // joint from the jump (h_c times the jump), mean jump over the joint.
  static double[] flows(Model model, String data, double source) {
    double[][] all = flowSeries(model, data);
    double[] out = new double[8];
    for (int j = 0; j < 5; j++) {
      out[j] = all[j][0];
    }
    out[5] = source - out[2];
    out[6] = all[5][0];
    out[7] = all[6][0];
    return out;
  }

  // The same, every output time of the transient: column j * n + k = quantity j at time k.
  static double[] flowsTransient(Model model, double source, double[] stored) {
    double[][] all = flowSeries(model, "dset2");
    int n = all[0].length;
    double[] out = new double[8 * n];
    for (int k = 0; k < n; k++) {
      for (int j = 0; j < 5; j++) {
        out[j * n + k] = all[j][k];
      }
      out[5 * n + k] = source - all[2][k] - stored[k];
      out[6 * n + k] = all[5][k];
      out[7 * n + k] = all[6][k];
    }
    return out;
  }

  // On each joint face, the conductive flux of the copper side and of the steel side along
  // +x (face x = 0.02 m) or +y (face y = 0.02 m): up() or down(), whichever has the copper's
  // conductivity (400 W/(m K)), decided point by point.
  static double[][] flowSeries(Model model, String data) {
    double[] cold = surface(model, data, "geom1_sel_cold", "ht.ntflux");
    double[] top = surface(model, data, "geom1_sel_top", "ht.ntflux");
    double[] topCu = surface(model, data, "geom1_sel_top_cu", "ht.ntflux");
    double[] copperX = surface(model, data, "geom1_sel_joint_x", side("x", true));
    double[] copperY = surface(model, data, "geom1_sel_joint_y", side("y", true));
    double[] steelX = surface(model, data, "geom1_sel_joint_x", side("x", false));
    double[] steelY = surface(model, data, "geom1_sel_joint_y", side("y", false));
    // The jump T_cu - T_st, side picked by the conductivity as for the fluxes.
    String jump = "if(up(ht.kxx)>200[W/(m*K)],up(T)-down(T),down(T)-up(T))";
    double[] contact = surface(model, data, "geom1_sel_joint", HC + "*" + jump, "W");
    double[] jumpIntegral = surface(model, data, "geom1_sel_joint", jump, "K*m^2");
    int n = cold.length;
    double[] copper = new double[n];
    double[] steel = new double[n];
    double[] jumpMean = new double[n];
    for (int k = 0; k < n; k++) {
      copper[k] = copperX[k] + copperY[k];
      steel[k] = steelX[k] + steelY[k];
      jumpMean[k] = jumpIntegral[k] / JOINT_AREA;
    }
    return new double[][] {cold, top, topCu, copper, steel, contact, jumpMean};
  }

  static String side(String axis, boolean copper) {
    String a = "up(ht.dflux" + axis + ")", b = "down(ht.dflux" + axis + ")";
    return copper ? "if(up(ht.kxx)>200[W/(m*K)]," + a + "," + b + ")"
        : "if(up(ht.kxx)>200[W/(m*K)]," + b + "," + a + ")";
  }

  // Make the direct solver (MUMPS) the linear solver of a stationary or time-dependent
  // solver node, switching off any iterative one; the configuration is printed to the log.
  static void direct(Model model, String sol, String solver) {
    var node = model.sol(sol).feature(solver);
    String tag = null;
    for (String t : node.feature().tags()) {
      String type = node.feature(t).getType();
      System.out.println(sol + "/" + solver + "/" + t + ": " + type);
      if (type.equals("Direct")) {
        tag = t;
      }
    }
    if (tag == null) {
      tag = "direct";
      node.create(tag, "Direct");
    }
    node.feature(tag).set("linsolver", "mumps");
    for (String t : node.feature().tags()) {
      if (node.feature(t).getType().equals("Iterative")) {
        node.feature(t).active(false);
      }
    }
    node.feature(tag).active(true);
  }

  static void box(com.comsol.model.GeomSequence geom, String tag, int dim, double x0, double x1,
      double y0, double y1, double z0, double z1) {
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
    String tag = "interp_" + data + "_" + coords[0].length;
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

  static String tagOf(String prefix, String data, String selection, String expr) {
    return (prefix + "_" + data + "_" + selection + "_" + expr).replaceAll("[^A-Za-z0-9_]", "_");
  }

  static double[] surface(Model model, String data, String selection, String expr) {
    return surface(model, data, selection, expr, "W");
  }

  static double[] surface(Model model, String data, String selection, String expr,
      String unit) {
    String tag = tagOf("int", data, selection, expr);
    if (!java.util.Arrays.asList(model.result().numerical().tags()).contains(tag)) {
      model.result().numerical().create(tag, "IntSurface");
    }
    var f = model.result().numerical(tag);
    f.set("data", data);
    f.selection().named(selection);
    f.set("expr", new String[] {expr});
    f.set("unit", new String[] {unit});
    return f.getReal()[0];
  }

  static double[] volume(Model model, String type, String data, String expr, String unit,
      String selection) {
    String tag = tagOf(type, data, selection == null ? "all" : selection, expr);
    if (!java.util.Arrays.asList(model.result().numerical().tags()).contains(tag)) {
      model.result().numerical().create(tag, type);
    }
    var f = model.result().numerical(tag);
    f.set("data", data);
    if (selection == null) {
      f.selection().all();
    } else {
      f.selection().named(selection);
    }
    f.set("expr", new String[] {expr});
    f.set("unit", new String[] {unit});
    return f.getReal()[0];
  }

  static com.comsol.model.TableFeature table(Model model, String tag, String[] headers) {
    model.result().table().create(tag, "Table");
    model.result().table(tag).setColumnHeaders(headers);
    return model.result().table(tag);
  }

  static String[] concat(String[] a, String[] b) {
    String[] out = java.util.Arrays.copyOf(a, a.length + b.length);
    System.arraycopy(b, 0, out, a.length, b.length);
    return out;
  }

  static double[] concat(double[] a, double[] b) {
    double[] out = java.util.Arrays.copyOf(a, a.length + b.length);
    System.arraycopy(b, 0, out, a.length, b.length);
    return out;
  }

  public static void main(String[] args) {
    run();
  }
}
