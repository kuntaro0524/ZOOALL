import csv
import os
import math
import tempfile
import textwrap
from pathlib import Path

import pytest

from KUMA import KUMA

@pytest.fixture
def kuma_env(monkeypatch, tmp_path):
    # beamline.ini と dose CSV をテスト用に作る
    dose_csv = tmp_path / "dose.csv"
    dose_csv.write_text(
        textwrap.dedent("""\
        energy,dose_mgy_per_photon_density
        8.0,1.0e-10
        10.0,1.2e-10
        12.0,1.4e-10
        14.0,1.6e-10
        16.0,1.8e-10
        """)
    )

    config_dir = tmp_path / "config"
    config_dir.mkdir()

    beamline_ini = config_dir / "beamline.ini"
    beamline_ini.write_text(
        textwrap.dedent(f"""\
        [files]
        dose_csv = {dose_csv}
        """)
    )

    monkeypatch.setenv("ZOOCONFIGPATH", str(config_dir))
    return KUMA()


@pytest.mark.parametrize("sample, solvent", [("lys", 0.38), ("zoo", 0.51)])
def test_raddose_sulfur_and_solvent(tmp_path, sample, solvent):
    from Libs.Raddose import Raddose

    rad = Raddose()
    rad.common_dir = str(tmp_path)
    rad.sample = sample
    rad.writeCom()  # 入力を書くだけ。csh や RADDOSE は実行しない。
    lines = Path(rad.comfile).read_text().splitlines()
    assert "NRES 129" in lines
    assert "NMON 8" in lines
    assert [line for line in lines if line.startswith("PATM")] == ["PATM S 10"]
    assert f"SOLVENT {solvent:.2f}" in lines
    assert "SATM Na 1500.0 CL 1500.0" in lines
    cell = next(line for line in lines if line.startswith("CELL "))
    a, b, c, alpha, beta, gamma = map(float, cell.split()[1:])
    assert (alpha, beta, gamma) == (90, 90, 90)
    assert math.isclose(a * b * c * (1 - solvent), 78 * 78 * 36 * 0.62, rel_tol=1e-7)


def test_standard_zoo_dose_table(kuma_env):
    table = Path(__file__).resolve().parents[1] / "Libs" / "en_dose.csv"
    kuma_env.dose_limit_file = str(table)
    with table.open(newline="") as fp:
        reader = csv.reader(fp)
        assert next(reader) == ["energy", "dose_mgy_per_photon_density"]
        rows = [(float(e), float(k)) for e, k in reader]
    assert [e for e, _ in rows] == [6 + i / 2 for i in range(88)]
    coeffs = [k for _, k in rows]
    assert all(a > b > 0 for a, b in zip(coeffs, coeffs[1:]))
    for energy, expected in [(6, 2.30e-9), (12.5, 5.37e-10), (49.5, 2.62e-11)]:
        assert math.isclose(kuma_env.getDoseCoeffPerPhoton(energy), expected)

    # 1 Å は表の格子点の間。RADDOSE 2 の直接計算値と補間値を比較する。
    coeff, limit = kuma_env.getDoseLimitParams(10.0, 12.3984)
    assert math.isclose(coeff, 5.47e-10, rel_tol=0.003)
    assert math.isclose(limit, 1.830e10, rel_tol=0.003)


def test_getDose_monotonic_with_flux(kuma_env):
    kuma = kuma_env
    beam_h = 10.0
    beam_v = 10.0
    energy = 12.3984
    exp_time = 0.02
    wavelength = 12.3984 / energy

    dose_low = kuma.getDose(beam_h, beam_v, 1.0e12, wavelength=wavelength, exp_time=exp_time)
    dose_high = kuma.getDose(beam_h, beam_v, 2.0e12, wavelength=wavelength, exp_time=exp_time)

    assert dose_high > dose_low
    assert math.isclose(dose_high / dose_low, 2.0, rel_tol=1e-6)


def test_getDose_monotonic_with_beam_area(kuma_env):
    kuma = kuma_env
    energy = 12.3984
    flux = 1.0e12
    exp_time = 0.02
    wavelength = 12.3984 / energy

    dose_small_beam = kuma.getDose(10.0, 10.0, flux, wavelength=wavelength, exp_time=exp_time)
    dose_large_beam = kuma.getDose(20.0, 20.0, flux, wavelength=wavelength, exp_time=exp_time)

    assert dose_large_beam < dose_small_beam
    # 面積4倍なら dose は1/4になるはず
    assert math.isclose(dose_small_beam / dose_large_beam, 4.0, rel_tol=1e-6)


def test_getDose_monotonic_with_exptime(kuma_env):
    kuma = kuma_env
    beam_h = 10.0
    beam_v = 10.0
    flux = 1.0e12
    energy = 12.3984
    wavelength = 12.3984 / energy

    dose_short = kuma.getDose(beam_h, beam_v, flux, wavelength=wavelength, exp_time=0.01)
    dose_long = kuma.getDose(beam_h, beam_v, flux, wavelength=wavelength, exp_time=0.02)

    assert dose_long > dose_short
    assert math.isclose(dose_long / dose_short, 2.0, rel_tol=1e-6)


def test_getDoseLimitParams_density_matches_inverse_relation(kuma_env):
    kuma = kuma_env
    energy = 12.3984

    dose_per_photon, density_limit = kuma.getDoseLimitParams(aimed_dose=10.0, energy=energy)

    # 10 MGy 到達密度と 1 photon あたり dose の積は概ね 10 MGy
    # CSV の意味づけが一貫しているかの確認
    total = dose_per_photon * density_limit
    assert math.isclose(total, 10.0, rel_tol=1e-3)

def test_kuma_helical_consistency(kuma_env):
    kuma = kuma_env

    cond = {
        "mode": "helical",
        "dose_ds": 10.0,
        "dist_ds": 120.0,
        "ds_hbeam": 10.0,
        "ds_vbeam": 10.0,
        "wavelength": 1.0,
        "exp_ds": 0.02,
        "total_osc": 360.0,
        "osc_width": 0.1,
        "reduced_fact": 1.0,
        "ntimes": 1,
    }

    flux = 1e12
    dist_vec = 0.1  # mm

    exp_time, trans = kuma.getBestCondsHelical(cond, flux, dist_vec)

    assert exp_time > 0
    assert trans > 0
    assert kuma.getDose(
        cond["ds_hbeam"], cond["ds_vbeam"], flux * trans, cond["wavelength"], exp_time
    ) > 0


def test_convDoseToExptimeLimit_roundtrip(kuma_env):
    kuma = kuma_env
    beam_h = 10.0
    beam_v = 10.0
    flux = 1.0e12
    wavelength = 1.0
    energy = 12.3984/wavelength
    target_dose = 10.0

    exptime_limit = kuma.convDoseToExptimeLimit(
        target_dose, beam_h, beam_v, flux, wavelength
    )
    estimated_dose = kuma.getDose(beam_h, beam_v, flux, wavelength, exptime_limit)

    assert math.isclose(estimated_dose, target_dose, rel_tol=1e-3)


import numpy as np

def test_getDose_matches_definition(kuma_env):
    """
    dose = flux_density * exposure_time * dose_coeff
    が成立しているか確認
    """

    kuma = kuma_env

    # テスト条件（適当だが現実的な値）
    beam_h = 10.0  # um
    beam_v = 10.0  # um
    flux = 1e12    # photons/sec
    energy = 12.3984
    exp_time = 0.1 # sec

    # KUMAの計算
    dose = kuma.getDose(beam_h, beam_v, flux, wavelength=1.0, exp_time=exp_time)

    # 手計算
    flux_density = flux / (beam_h * beam_v)
    dose_coeff = kuma.getDoseCoeffPerPhoton(energy)
    expected = flux_density * exp_time * dose_coeff

    # 比較
    assert np.isclose(dose, expected, rtol=1e-6), \
        f"dose mismatch: got={dose}, expected={expected}"

def test_getDose_linear_with_time(kuma_env):
    kuma = kuma_env

    beam_h = 10
    beam_v = 10
    flux = 1e12
    energy = 12.3984
    wavelength = 12.3984 / energy

    d1 = kuma.getDose(beam_h, beam_v, flux, wavelength=wavelength, exp_time=0.1)
    d2 = kuma.getDose(beam_h, beam_v, flux, wavelength=wavelength, exp_time=0.2)

    assert abs(d2 - 2*d1) / d1 < 1e-6


def test_getDose_inverse_with_area(kuma_env):
    kuma = kuma_env

    flux = 1e12
    energy = 12.3984
    wavelength = 12.3984 / energy
    exp_time = 0.1

    d1 = kuma.getDose(10, 10, flux, wavelength=wavelength, exp_time=exp_time)
    d2 = kuma.getDose(20, 20, flux, wavelength=wavelength, exp_time=exp_time)

    assert d2 < d1


