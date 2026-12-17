#!/usr/bin/env python
"""手動ラスター測定のディレクトリ(diffscan.log, _spotfinder/summary.dat)から
Multi 測定のスケジュールファイルを直接作る。

phi は実行時に Device 経由で取得する（--phi で上書き可）。
flux は beamsize.conf（ZOO本体と同じ）から引く（--flux で上書き、--measure_flux で測定）。
測定条件は multi_config.ini を読み、--key value で上書きできる。

例:
  make_multi_from_scan.py /path/to/scan00/2d 20 80 -o /path/to/data00 --dist_ds 150
"""
import os, sys, argparse, configparser, logging

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "Libs"))

import AnaHeatmap
import CrystalList

DEFAULT_CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "multi_config.ini")

# (key, type)
COND_KEYS = [
    ("ds_hbeam", float), ("ds_vbeam", float), ("wavelength", float),
    ("dist_ds", float), ("total_osc", float), ("osc_width", float),
    ("dose_ds", float), ("exp_ds", float), ("reduced_fact", float),
    ("ntimes", int), ("cry_max_size_um", float), ("maxhits", int),
    ("scan_prefix", str), ("data_prefix", str), ("sample_name", str), ("mode", str),
]


def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("scan_dir", help="diffscan.log のあるディレクトリ")
    p.add_argument("score_min", type=int)
    p.add_argument("score_max", type=int)
    p.add_argument("-o", "--outdir", default=None, help="multi.sch の出力先 (default: scan_dir)")
    p.add_argument("--config", default=DEFAULT_CONFIG)
    p.add_argument("--phi", type=float, default=None, help="測定中心角。省略時は Device から取得")
    p.add_argument("--flux", type=float, default=None,
                   help="photons/s。省略時は beamsize.conf からビームサイズ・波長で引く")
    p.add_argument("--measure_flux", action="store_true",
                   help="Device.measureFlux() で測定して使う（シャッター操作あり）")
    p.add_argument("--same_point", type=int, default=1, help="1: 同一点繰り返し, 0: dose slicing")
    for key, typ in COND_KEYS:
        p.add_argument("--" + key, type=typ, default=None)
    return p.parse_args()


def load_cond(args):
    cp = configparser.ConfigParser()
    if not cp.read(args.config):
        sys.exit("config not found: %s" % args.config)
    cond = {}
    for key, typ in COND_KEYS:
        override = getattr(args, key)
        cond[key] = override if override is not None else typ(cp.get("multi", key))
    cond["score_min"] = args.score_min
    cond["score_max"] = args.score_max
    return cond


def init_device_without_zoo(blf):
    """BLFactory.initDevice() から Zoo.connect()（BSS 5555番）を除いたもの。

    BSS コンソールモードが起動していなくても、メッセージサーバー経由で
    Device / Gonio（φ取得）が使える。BL44XU は bssr が必要なので未対応。
    """
    import socket
    import Device
    import Gonio
    if blf.beamline == "BL44XU":
        sys.exit("BL44XU needs the BSS connection; use BLFactory.initDevice().")
    blf.ms = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blf.ms.connect((blf.blanc_address, 10101))
    blf.device = Device.Device(blf.ms)
    blf.device.init()
    blf.gonio = Gonio.Gonio(blf.ms)
    blf.device.setGonio(blf.gonio)
    blf.isInit = True


def main():
    args = parse_args()
    logging.basicConfig(level=logging.INFO)
    cond = load_cond(args)
    scan_dir = os.path.abspath(args.scan_dir)
    outdir = os.path.abspath(args.outdir or scan_dir)
    os.makedirs(outdir, exist_ok=True)

    # 1. ヒートマップ解析 -> 結晶座標
    ahm = AnaHeatmap.AnaHeatmap(scan_dir)
    ahm.setMinMax(cond["score_min"], cond["score_max"])
    crystal_array = ahm.searchMulti(cond["scan_prefix"], cond["cry_max_size_um"] / 1000.0)
    glist = CrystalList.CrystalList(crystal_array).getSortedPeakCodeList()[:cond["maxhits"]]
    print("Found crystals: %d" % len(glist))
    if not glist:
        sys.exit("No crystal found. Check score range / scan_prefix.")

    with open(os.path.join(outdir, "collected.dat"), "w") as f:
        f.write("# Found crystals = %5d\n" % len(glist))
        for x, y, z in glist:
            f.write("%8.4f %8.4f %8.4f\n" % (x, y, z))

    # 2. phi / flux を Device 経由で取得
    import BLFactory
    import LoopMeasurement
    blf = BLFactory.BLFactory()
    init_device_without_zoo(blf)
    dev = blf.device

    phi = args.phi
    if phi is None:
        phi = dev.gonio.getXYZPhi()[3]
    if args.measure_flux:
        flux = dev.measureFlux()
    elif args.flux is not None:
        flux = args.flux
    else:
        # ZOO本体と同じ: beamline.ini [files] beamsize_conf_file (beamsize.conf) から引く
        import BeamsizeConfig
        flux = BeamsizeConfig.BeamsizeConfig().getFluxAtWavelength(
            cond["ds_hbeam"], cond["ds_vbeam"], cond["wavelength"])
    print("phi_mid = %.3f deg, flux = %.3e photons/s" % (phi, flux))

    # 3. スケジュール生成
    lm = LoopMeasurement.LoopMeasurement(blf, outdir, cond["sample_name"])
    lm.multi_dir = outdir
    lm.wavelength = cond["wavelength"]
    sch = lm.genMultiSchedule(phi, glist, cond, flux, prefix=cond["data_prefix"],
                              same_point=bool(args.same_point))
    print("Schedule file: %s" % sch)


if __name__ == "__main__":
    main()
