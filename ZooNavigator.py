import os
import traceback
import logging
import numpy as np
import sys

import Zoo
import AttFactor
import LoopMeasurement
import BeamsizeConfig
import datetime
import StopWatch
import Device
import HEBI
import DumpRecover
import AnaHeatmap
import ESA
import KUMA
import CrystalList
import MyDate
import DiffscanMaster
from Libs import BSSconfig
import cv2
import time
import math
from ZooMyException import *
from html_log_maker import ZooHtmlLog
from ErrorCode import ErrorCode

import logging
import logging.config
import json

import os
from configparser import ConfigParser, ExtendedInterpolation
from datetime import datetime, timezone, timedelta

def check_abort(lm):
    print("Abort check")
    ret = lm.isAbort()
    if ret: print("ABORTABORT")
    return ret

# Version 2.1.0 modified on 2019/07/04 K.Hirata
# Version 2.1.1 modified on 2019/07/23 K.Hirata
# Version 2.1.2 modified on 2019/10/26 K.Hirata at BL45XU
# Version 5.0.0 modified on 2025/02/14 K.Hirata at BL32XU www
# Version 5.0.1 modified on 2025/02/26 K.Hirata at C10 to merge BL45XU codes to ZOOALL repository

class ZooNavigator():
    def __init__(self, blf, esa_csv="", is_renew_db=False):
        # From arguments
        # BLFactory containing zoo, ms, device already initialized in calling function.
        self.blf = blf
        self.zoo = self.blf.zoo
        self.esa_csv = esa_csv
        self.ms = self.blf.ms

        # Device settings
        # this has a gonio instance already for BL44XU and others.
        self.dev = self.blf.device

        # Beam dump treatment
        self.dump_recov = DumpRecover.DumpRecover(self.dev)
        self.recoverOption = False

        # Back img
        self.backimg = "dummy.ppm"

        # BSS configure file path
        # beamline.ini から読み込む 
        self.config = ConfigParser(interpolation=ExtendedInterpolation())
        self.config.read("%s/beamline.ini" % os.environ['ZOOCONFIGPATH'])
        self.config_file = self.config.get("files", "bssconfig_file")
        # directory to store background images.
        self.backimage_dir = self.config.get("dirs", "backimage_dir")

        # ECHAを利用した測定かどうか？
        self.isECHA = self.config.getboolean("ECHA", "isECHA")

        # beamline name is read from 'beamline.ini'
        # section:beamline, option: beamline
        self.beamline = self.config.get("beamline", "beamline")

        # background mean value threshold
        self.back_mean_thresh = self.config.getint("capture", "back_mean_thresh")

        # Attenuator index
        self.att = AttFactor.AttFactor()

        # Limit for raster scan
        self.limit_of_vert_velocity = 400.0  # [um/sec]

        self.logger = logging.getLogger('ZOO').getChild("ZooNavigator")

        self.stopwatch = StopWatch.StopWatch()

        # Data processing file
        self.isOpenDPfile = False

        # Checking data processing file
        self.isDPheader = False

        # Goniometer positions 
        # The values will be updated by the current pin position
        self.sx = 1.0
        self.sy = -7.74
        self.sz = -1.00

        # Goniometer mount position( will be read from BSS configure file)
        self.mx = 1.0
        self.my = -7.74
        self.mz = -1.00

        # DB name
        self.phosec_meas = 0
        # DB is updated or not (using CSV file)
        self.is_renew_db = is_renew_db

        # Background image -> back ground is okay for one capture for each run
        self.isCaptured = False

        # Helical debugging
        self.helical_debug = False

        # Measured flux and Beam size
        self.meas_beamh_list = []
        self.meas_beamv_list = []
        self.meas_flux_list = []
        self.meas_wavelength_list = []

        self.needMeasureFlux = True  # test at 2019/06/18 at BL45XU

        # If BSS can change beamsize via command
        self.doesBSSchangeBeamsize = True

        # For cleaning information
        self.num_pins = 0
        self.n_pins_for_cleaning = 16
        self.cleaning_interval_hours = 1.0  # [hour]
        self.time_for_elongation = 0.0  # [sec]

        # Bukkake & capture
        self.isZoomCapture = True

        # Time limit
        self.time_limit_ds = 9999  # [hours]

        # Detailed raster scan with smaller step
        # derived from "ZOO45XU" 2025/02/27 10:00 K. Hirata
        self.isSpecialRasterStep = False
        self.beamsize_thresh_special_raster = 50.0
        self.special_raster_step = 25.0 # [um]

        # isDark flag : read from 'beamline.ini'
        # section: special_setting, option: isDark, value: boolean
        self.isDark = self.config.getboolean("special_setting", "isDark")

    def readZooDB(self, dbfile):
        self.esa = ESA.ESA(dbfile)
        return True

    def setTimeLimit(self, time_hours):
        self.time_limit_ds = time_hours

    # This function was copied from ZOO45XU 2025/02/27 10:00 K. Hirata
    def setSpecialRasterStepFromBeamsize(self, cond):
        if cond['raster_vbeam'] >= self.beamsize_thresh_special_raster and \
                cond['raster_hbeam'] >= self.beamsize_thresh_special_raster:
            self.logger.info("Special raster scan step setting is activated.")
            self.logger.info("Current step size = %8.3f um" % self.special_raster_step)
            self.lm.setSpecialRasterStep(self.special_raster_step)
        else:
            self.logger.info("Special raster scan step setting is activated.")
            self.logger.info("But step is not changed now. beam size = V%5.2f x H%5.2f " %
                             (cond['raster_vbeam'], cond['raster_hbeam']))
            return

    def prepESA(self, doesExist = False):
        self.logger.info("Preparation of ZOO database file from input CSV file. %s" % self.esa_csv)
        # Root directory from CSV file
        root_dir = open(self.esa_csv, "r").readlines()[1].replace("\"","").split(",")[0]
        if os.path.exists(root_dir) == False:
            os.makedirs(root_dir)
        # zoo.db file check and remake and save
        d = MyDate.MyDate()
        time_str = d.getNowMyFormat(option="sec")
        dbfile = "%s/zoo_%s.db" % (root_dir, time_str)
        self.esa = ESA.ESA(dbfile)
        self.esa.makeTable(self.esa_csv, force_to_make=self.is_renew_db)
        return True

    def recoverOptionOn(self):
        self.recoverOption = True

    def rebootVservPC(self):
        command = "ssh 192.168.163.6 \"reboot\""
        os.system(command)

    # 2019/06/11 Simply measure flux
    def measureFlux(self, cond):
        # Wavelength is changed
        en = 12.3984 / cond['wavelength']
        # check energy
        self.checkEnergy(cond, isTune=True)
        # If the flux was measured in this beam sizes
        check_index = 0
        # Beam size for checking whether its flux was measured or not
        beamh = cond['ds_hbeam']
        beamv = cond['ds_vbeam']
        # Checking if the flux was measured or not
        if len(self.meas_beamh_list) != 0:
            for beamh_check, beamv_check, flux_check, wave_check in zip(self.meas_beamh_list, self.meas_beamv_list,
                                                                        self.meas_flux_list, self.meas_wavelength_list):
                if beamh_check == beamh and beamv_check == beamv and wave_check == cond['wavelength']:
                    self.logger.info("The flux has been measured already. Return to the main routine.")
                    nownownow = datetime.now()
                    logstr = "%s %f(H)[um] x %f(V)[um] PIN PHOSEC=%8.2e phs/sec." % \
                             (nownownow, beamh, beamv, float(flux_check))
                    self.logger.info("%s\n" % logstr)
                    # Now set the measured photon flux to self.phosec_meas
                    self.phosec_meas = flux_check
                    return
        else:
            self.logger.info("The flux has not been measured yet. Now, it will be measured.")

        # unmount current pin
        self.zoo.dismountCurrentPin()

        # Beam size change
        if self.doesBSSchangeBeamsize == True:
            current_beam_index = self.zoo.getBeamsize()
            beamsizeconf = BeamsizeConfig.BeamsizeConfig()
            self.beamsize_index = beamsizeconf.getBeamIndexHV(cond['ds_hbeam'], cond['ds_vbeam'])
            if current_beam_index != self.beamsize_index:
                self.logger.info("Beam size will be changed from now.")
                self.logger.info("Beamsize index = %5d" % self.beamsize_index)
                self.zoo.setBeamsize(self.beamsize_index)

        # Measure the flux
        self.logger.info("Measuring photon flux....")
        self.phosec_meas = self.dev.measureFlux()
        # 2020/07/17 To be fixed.
        # 2021/04/12 Test without no X-ray beam
        if self.phosec_meas < 1E10:
            self.logger.info("Illegally weak X-ray... but test will continue (test mode w/o X-ray beam)")
            sys.exit()

        # Adding measured flux & beam size to the list
        self.meas_beamh_list.append(beamh)
        self.meas_beamv_list.append(beamv)
        self.meas_wavelength_list.append(cond['wavelength'])
        self.meas_flux_list.append(self.phosec_meas)

        # Writing down the log file
        nownownow = datetime.now()
        self.logger.info("================================================================")
        self.logger.info("-- Flux will be measured at the time when beam size is changed--")
        self.logger.info("================================================================")
        logstr = "%s %f[um] x %f[um] W.L.= %7.5f A. PIN PHOSEC=%8.2e phs/sec." % (nownownow,
                                                                                  cond['ds_hbeam'],
                                                                                  cond['ds_vbeam'],
                                                                                  cond['wavelength'],
                                                                                  self.phosec_meas)
        self.logger.info("%s" % logstr)

    def getBackgroundImage(self):
        self.logger.debug("getBackGroundImage starts..")
        # Check if the pin is mounted or not
        try:
            self.zoo.dismountCurrentPin()
        except ZooMyException as tttt:
            self.logger.info("dismounting sample for capturing background image failed.")
            sys.exit()
        # Background image for centering
        self.backimg = "%s/%s" % (self.backimage_dir, datetime.now().strftime("back-%y%m%d%H%M.ppm"))
        self.logger.debug("Before while loop for capturing.")
        while (True):
            try:
                self.dev.prepCentering(zoom_out=True)
                # Wait time for 5 secs
                time.sleep(5.0)
                self.logger.debug("Dummy capture for the first image")
                self.dev.capture.capture(self.backimg, wait_time=1.0)
                time.sleep(0.5)
                self.logger.debug("The 2nd image..")
                self.dev.capture.capture(self.backimg)
            except ZooMyException as tttt:
                raise ZooMyException("Capture background file failed")
                sys.exit()

            timg = cv2.imread(self.backimg)
            mean_value = timg.mean()
            self.logger.debug("Checking the file size and background level.")

            if self.isDark == False and mean_value < self.back_mean_thresh:
                self.logger.info("Mean value of the image is %5d" % mean_value)
                self.logger.info(f"Background image seems to be bad with lower mean value than {self.back_mean_thresh} in Light!")
                continue
            elif self.isDark == True and self.back_mean_thresh < 35:
                self.logger.info("Dark experiments: mean value of the image is %5d" % mean_value)
                self.logger.info("Background image seems to be bad with lower mean value than 50 in Dark!")
                continue
            else:
                self.logger.info("Background image seems to be good!")
                break

        self.logger.info("New background file has been replaced to %s" % self.backimg)
        self.dev.capture.disconnect()
        self.isCaptured = True
        # set beamsize index to the initial one : this is especially for BL44XU
        self.zoo.setBeamsize(1)

        return self.backimg

    def prepAttCondition(self, cond):
        # Attenuator thickness for raster scan
        att_fact = AttFactor.AttFactor(self.config_file)
        trans = cond['att_raster'] / 100.0
        best_thick = att_fact.getBestAtt(cond['wavelength'], trans)
        self.logger.info("Transmission is set to %5.2f percent" % trans)
        self.att_idx = att_fact.getAttIndexConfig(best_thick)

    def checkEnergy(self, cond, isTune=True):
        # Wavelength is changed
        current_wave = self.zoo.getWavelength()
        measure_wave = cond['wavelength']
        change_flag = False
        self.logger.info("wavelength check: CURR:%8.4f A-> COND:%8.4f A" % (current_wave, measure_wave))
        if math.fabs(current_wave - measure_wave) > 0.0001:
            self.zoo.setWavelength(measure_wave)
            change_flag = True
            self.stopwatch.setTime("last_energy_change")
        # when this is the first pin. Stopwatch should be set also
        elif cond['o_index'] == 0:
            self.stopwatch.setTime("last_energy_change")

        return change_flag

    def goAroundECHA(self, exid):
        # ECHA class 
        # zoo_id is identical for each 'ZOOPREP' sheet.
        from ECHA.ESAloaderAPI import ESAloaderAPI
        self.echa_esa = ESAloaderAPI(exid=exid)
        # prepare ESA
        self.echa_esa.prep()
        user_name = self.echa_esa.get_username()
        # Zoo context 
        import ECHA.ZooContext as ZooContext
        self.zoo_context = ZooContext.ZooContext()
        self.zoo_context.set_zoo_exid(exid)
        self.zoo_context.set_username(self.echa_esa.get_username())

        # Zoom out
        self.dev.zoom.zoomOut()
        # save the starting time for this data collection
        self.stopwatch.setTime("start_data_collection")
        # set the initial time for cleaning
        self.stopwatch.setTime("last_cleaning")
        while (1):
            # Get a condition of the most important pin stored in a current zoo.db
            try:
                self.logger.info("Trying to get the prior pin")
                # getNextPin
                dict_next = self.echa_esa.getNextPin()
                # dict_next がNoneの場合には測定を終了する
                if dict_next is None:
                    self.logger.info("All measurements have been finished.")
                    return self.num_pins
                # o_indexを抜き出す
                o_index = dict_next['o_index']
                p_index = dict_next['p_index']
                # 'zoo_samplepin_id' 
                zoo_samplepin_id = dict_next['zoo_samplepin_id']
                # acquire condition
                cond = self.echa_esa.getCond(zoo_samplepin_id)
                # cond に o_index,p_indexを追加する
                cond['o_index'] = o_index
                cond['p_index'] = p_index
                print(f"#########################################")
                print(f"cond: {cond}")
                print(f"#########################################")
                self.processLoop(cond, checkEnergyFlag=True)
                self.logger.info("ZN: processLoop has been finished for this pin.")

            except ZooMyException as ttt:
                # Logging a caught exception message from modules.
                exception_message = ttt.args[0]
                self.logger.info("+++ Caught exception in a main loop.:%s +++" % exception_message)

                if self.num_pins == 0:
                    message = "Exception in ZN.processLoop: Please check CSV file or ZOODB file."
                else:
                    message = "All measurements have been finished."
                self.logger.info(message)
                # dismount current pin
                self.zoo.dismountCurrentPin()

                return self.num_pins

            # Checking points
            # Check for total consumed time
            lap_time = self.stopwatch.calcTimeFrom("start_data_collection") / 3600.0  # hours
            residual_time_for_ds = self.time_limit_ds - lap_time

            self.logger.info("Lap time for data collection: %5.2f hours (residual= %5.2f hours)" % (
                lap_time, residual_time_for_ds))

            if residual_time_for_ds < 0.0:
                self.logger.info("Data collection has been finished due to the booked time finish.")
                self.logger.info("Consumed time = %8.4f hours" % lap_time)
                return self.num_pins

            # Time from last cleaning
            self.logger.info("Checking the cleaning interval time...")
            time_from_last_cleaning = self.stopwatch.calcTimeFrom("last_cleaning")
            residual_time_for_next_cleaning = self.cleaning_interval_hours * 3600 - time_from_last_cleaning
            self.logger.info("Time from last cleaning: %s seconds (%s remains)" % (
                time_from_last_cleaning, residual_time_for_next_cleaning))
            if residual_time_for_next_cleaning < 0:
                # cleaning
                self.zoo.cleaning()
                self.zoo.waitSPACE()
                # Set the new 'last_cleaning' time
                self.stopwatch.setTime("last_cleaning")

    def goAround(self, zoodb="none"):
        # Common settings
        self.logger.info(f"ZooDB: {zoodb}")
        if zoodb == "none":
            self.prepESA()
        else:
            self.readZooDB(zoodb)
        # Zoom out
        self.dev.zoom.zoomOut()
        # save the starting time for this data collection
        self.stopwatch.setTime("start_data_collection")
        # set the initial time for cleaning
        self.stopwatch.setTime("last_cleaning")
        while (1):
            # Get a condition of the most important pin stored in a current zoo.db
            try:
                self.logger.info("Trying to get the prior pin")
                cond = self.esa.getPriorPinCond()
                self.processLoop(cond, checkEnergyFlag=True)
                self.logger.info("ZN: processLoop has been finished for this pin.")
            except ZooMyException as ttt:
                # Logging a caught exception message from modules.
                exception_message = ttt.args[0]
                self.logger.info("+++ Caught exception in a main loop.:%s +++" % exception_message)

                if self.num_pins == 0:
                    message = "Exception in ZN.processLoop: Please check CSV file or ZOODB file."
                else:
                    message = "All measurements have been finished."
                self.logger.info(message)
                # Disumount pin
                self.zoo.dismountCurrentPin()

                return self.num_pins
            finally:
                # Check for total consumed time
                lap_time = self.stopwatch.calcTimeFrom("start_data_collection") / 3600.0  # hours
                residual_time_for_ds = self.time_limit_ds - lap_time

                self.logger.info("Lap time for data collection: %5.2f hours (residual= %5.2f hours)" % (
                    lap_time, residual_time_for_ds))

                if residual_time_for_ds < 0.0:
                    self.logger.info("Data collection has been finished due to the booked time finish.")
                    self.logger.info("Consumed time = %8.4f hours" % lap_time)
                    return self.num_pins

                # Time from last cleaning
                self.logger.info("Checking the cleaning interval time...")
                time_from_last_cleaning = self.stopwatch.calcTimeFrom("last_cleaning")
                residual_time_for_next_cleaning = self.cleaning_interval_hours * 3600 - time_from_last_cleaning
                self.logger.info("Time from last cleaning: %s seconds (%s remains)" % (
                    time_from_last_cleaning, residual_time_for_next_cleaning))
                if residual_time_for_next_cleaning < 0:
                    # cleaning
                    self.zoo.cleaning()
                    self.zoo.waitSPACE()
                    # Set the new 'last_cleaning' time
                    self.stopwatch.setTime("last_cleaning")

    def checkSkipped(self,cond):
        # ECHAを利用している場合
        if self.isECHA == True:
            zoo_samplepin_id = cond['zoo_samplepin_id']
            # ECHAのデータベースからスキップされたかどうかを確認
            if self.echa_esa.isSkipped(zoo_samplepin_id) == True:
                self.logger.info("zoo_samplepin_id=%5d is skipped" % zoo_samplepin_id)
                return True
            else:
                return False
        else:
            # ZOODBからスキップされたかどうかを確認
            if self.esa.isSkipped(cond['o_index']) == True:
                self.logger.info("o_index=%5d %s-%s is skipped" % (cond['o_index'], cond['puckid'], cond['pinid']))
                return True
            else:
                return False

        # isSkip が立っている場合にはTrueを返す

    def updateDBinfo(self, cond, param_name, param_value):
        if param_name == "meas_record" and isinstance(param_value, int):
            param_value = ErrorCode.getMessage(param_value)
        # ECHAを利用している場合
        if self.isECHA == True:
            zoo_samplepin_id = cond['zoo_samplepin_id']
            # param_name="isDone"の場合には zoo_samplepin を更新する必要がある
            if param_name == "isDone":
                p_index = cond['p_index']
                self.echa_esa.setDone(p_index, zoo_samplepin_id, param_value)
            else:
                # JSON
                param_json = {
                    "data": [{
                        param_name: param_value
                    }]
                }
                self.logger.info(f"param_json: {param_json}")
                self.echa_esa.postResult(zoo_samplepin_id, param_json)
        # ZOODBを利用している場合
        else:
            if not self.esa.updateValueAt(cond['o_index'], param_name, param_value):
                return

        if param_name == "isDone" and param_value != 0:
            self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(param_value))

    # 時間の記録をする
    # event_name: "meas_start", "meas_end", "mount_start", "mount_end", 
    # "cent_start", "cent_end", "raster_start", "raster_end", "ds_start", 
    # "ds_end", "dismount_start", "dismount_end"
    # ここでは時間を文字列として記録する。ECHAを利用する場合登録時間は当然
    # サーバーが持っているが、それとは別にZOO側での記録時間を登録する。
    # 2026/02/27時点ではECHAでRESULTSを一覧取得すると時間を単体で見るのが
    # 難しいため、時間を文字列で登録することにした。
    def updateTime(self, cond, event_name):
        # 許容される時間文字列
        list_event = ["meas_start", "meas_end", "mount_start", "mount_end",
                        "cent_start", "cent_end", "raster_start", "raster_end",
                        "ds_start", "ds_end", "dismount_start", "dismount_end"]
        # event_nameがlist_eventに含まれているかどうか
        if event_name not in list_event:
            self.logger.error("event_name is not correct.")
            return
        # JSTでの時間を文字列で取得
        jst = timezone(timedelta(hours=+9), 'JST')
        now_jst = datetime.now(jst)
        jst_timestr = now_jst.isoformat()
        # ECHAを利用している場合 (commentsを利用)
        if self.isECHA == True:
            zoo_samplepin_id = cond['zoo_samplepin_id']
            # ECHA用のパラメータ名
            echa_paramname = "t_" + event_name
            # JSON
            param_json = {
                "data":[{
                    echa_paramname: jst_timestr
                }]
            }
            self.echa_esa.postResult(zoo_samplepin_id, param_json)
        # ZOODBを利用している場合
        else:
            self.esa.addEventTimeAt(cond['o_index'], event_name)

    # ビームダンプ用の修正　2026/04/24
    def waitTillReadyWithBeamDumpCheck(self, cond, job_name="unknown"):
        """
        BSS の measurement query を監視しながら ready を待つ。

        仕様:
        - working_beam__dump__recovering は待機継続
        - working_Tuning は待機継続
        - ready_beam__dump__recovered を検知した場合:
            1. 直前JOBを異常終了として記録
            2. put/bss/reset_server_status を実行
            3. ready 復帰を確認
            4. 当該 pin の残り処理を中断する
        """
        self.logger.info(f"[BeamDump] waitTillReadyWithBeamDumpCheck starts. job={job_name}")

        while True:
            status = self.zoo.getMeasurementStatus()
            status_lower = status.lower()

            self.logger.debug(f"[BeamDump] BSS status={status}")

            if status_lower == "ready":
                self.logger.info(f"[BeamDump] BSS ready detected. job={job_name}")
                return

            if status_lower in (
                "working_beam__dump__recovering",
                "working_tuning",
            ):
                self.logger.warning(
                    f"[BeamDump] BSS is recovering/tuning after beam dump. "
                    f"job={job_name}, status={status}"
                )
                time.sleep(10.0)
                continue

            if status_lower == "ready_beam__dump__recovered":
                self.logger.warning(
                    f"[BeamDump] BSS returned ready_beam__dump__recovered. "
                    f"job={job_name}"
                )

                self.recordBeamDumpFailure(cond, job_name, status)
                self.resetBeamDumpStatusAndConfirmReady()

                raise BeamDumpRecoveredException(
                    f"Beam dump recovered during {job_name}. "
                    "Skip remaining procedures for this pin."
                )

            if status_lower.startswith("fail"):
                raise ZooMyException(f"BSS failure during {job_name}: {status}")

            if status_lower.startswith("fatal"):
                raise ZooMyException(f"BSS fatal error during {job_name}: {status}")

            if status_lower.startswith("working"):
                self.logger.info(f"[BeamDump] BSS working. job={job_name}, status={status}")
                time.sleep(2.0)
                continue

            raise ZooMyException(f"Unknown BSS status during {job_name}: {status}")

    def resetBeamDumpStatusAndConfirmReady(self):
        """
        ready_beam__dump__recovered を ready に戻し、ready復帰を確認する。
        """
        self.logger.warning("[BeamDump] reset_server_status will be sent to BSS.")

        try:
            self.zoo.resetServerStatus()
        except Exception as e:
            self.logger.error("[BeamDump] reset_server_status failed.", exc_info=True)
            raise ZooMyException(
                "Beam dump recovered, but reset_server_status failed. "
                "Operator intervention is required."
            )

        for i in range(30):
            status = self.zoo.getMeasurementStatus()
            status_lower = status.lower()

            self.logger.info(
                f"[BeamDump] confirming ready after reset: "
                f"trial={i+1}, status={status}"
            )

            if status_lower == "ready":
                self.logger.info("[BeamDump] BSS status was reset to ready.")
                return

            time.sleep(2.0)

        raise ZooMyException(
            "reset_server_status was sent, but BSS did not return to ready. "
            "Operator intervention is required."
        )

    def recordBeamDumpFailure(self, cond, job_name, status):
        """
        ビームダンプによって現在JOBが放棄されたことをDB/ログに記録する。
        """
        message = (
            f"Beam dump occurred/recovered during job={job_name}. "
            f"BSS status={status}. "
            "Current JOB was aborted by BSS. "
            "Remaining procedures for this pin will be skipped."
        )

        self.logger.warning("[BeamDump] " + message)

        # ErrorCode.py に専用コードを作るのが本来は望ましい。
        # 仮に未定義なら一時的に 9999 を使う。
        try:
            error_value = ErrorCode.BEAM_DUMP_RECOVERED.to_db_value()
        except AttributeError:
            error_value = 9999

        self.updateDBinfo(cond, "isDone", error_value)
        self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_value))
        self.updateDBinfo(cond, "log_beam_dump", message)

        # job_name に応じて時刻を閉じる
        if "raster" in job_name:
            self.updateTime(cond, "raster_end")

        if "ds" in job_name or "data_collection" in job_name:
            self.updateTime(cond, "ds_end")

        self.updateTime(cond, "meas_end")


    def processLoop(self, cond, checkEnergyFlag=False, measFlux=False):
        # Root directory
        root_dir = cond['root_dir']
        # priority index 
        o_index = cond['o_index']
        # For ECHA: zoo_samplepin_idが必要なので取得しておく
        if self.isECHA == True:
            zoo_samplepin_id = cond['zoo_samplepin_id']

        # Root directory : exisiting or not
        if os.path.exists(root_dir):
            self.logger.info("%s already exists" % root_dir)
        else:
            self.logger.info("%s is being made now..." % root_dir)
            os.makedirs(root_dir)

        # For data processing
        dp_file_name = "%s/data_proc.csv" % root_dir
        if self.isOpenDPfile == False:
            # 'data_proc.csv' does not exist
            if os.path.exists(dp_file_name) == False:
                self.data_proc_file = open(dp_file_name, "w")
                self.data_proc_file.write("topdir,name,anomalous\n")
            else:
                self.data_proc_file = open("%s/data_proc.csv" % root_dir, "a")
            # Flag for opening the data processing file
            self.isOpenDPfile = True

        if self.checkSkipped(cond) == True:
            self.logger.info("o_index=%5d %s-%s is skipped" % (o_index, cond['puckid'], cond['pinid']))
            return

        # Write log string
        self.logger.info(f"ZZZZZZZZZZZZZZZZZZZZZZZZZZZZ Wellcome to our ZOO ZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ")
        self.logger.info(f">>>>>>>>>>>>>>>> Processing {cond['puckid']}-{cond['pinid']:02d} <<<<<<<<<<<<<<<<<")
        self.logger.info(f"OOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOO")

        # Making root directory
        if os.path.exists(root_dir):
            self.logger.info("%s already exists" % root_dir)
        else:
            self.logger.info("%s is being made now..." % root_dir)
            os.makedirs(root_dir)

        # Getting puck information from SPACE server program
        self.zoo.getSampleInformation()

        # Background image should be done for each 'run'
        if self.isCaptured == False:
            self.logger.info("Now a new background image for centering will be captured.")
            self.getBackgroundImage()

        # For each pin, energy is checked.
        # Everytime, energy_change_flag is updated.
        if checkEnergyFlag == True:
            self.logger.info("Wavelength will be checked.")
            energy_change_flag = self.checkEnergy(cond)
            # When the energy was changed in checkEnergy function
            if energy_change_flag == True:
                if self.beamline.upper() == "BL45XU":
                    self.logger.info("Wavelength will be changed.")
                    self.zoo.setWavelength(cond['wavelength'])
                    sleep_time_mins = float(self.config.get("experiment", "wait_time_change_energy"))
                    self.logger.info("Wavelength has been changed. Waiting time is {sleep_time_mins} minutes.")
                    time.sleep(sleep_time_mins * 60)
                    self.logger.info("Tuning is required.")
                    # 2020/04/06 Dtheta1 tune will be conducted
                    self.logger.info("BOSS command : BLdtheta_tune will be run.")
                    self.zoo.runScriptOnBSS("BLdtheta_tune")
                    self.logger.info("BOSS command : BLTune will be run.")
                    self.zoo.runScriptOnBSS("BLTune")
                    self.dev.zoom.zoomOut()
                else:
                    self.logger.info("X-ray energy was changed. Waiting for 15 mins")
                    time.sleep(15 * 60)
            else:
                self.logger.info("Wavelength is not changed in this condition. Tuning is not required")

        # Beamsize setting
        if self.doesBSSchangeBeamsize == True:
            # Beamsize setting
            current_beam_index = self.zoo.getBeamsize()
            beamsizeconf = BeamsizeConfig.BeamsizeConfig()
            self.logger.debug(
                "Raster beam size = %5.2f(H) x %5.2f(V) [um]" % (cond['raster_hbeam'], cond['raster_vbeam']))
            self.beamsize_index = beamsizeconf.getBeamIndexHV(cond['raster_hbeam'], cond['raster_vbeam'])
            self.logger.info("Current beamsize index= %5d" % current_beam_index)
            if current_beam_index != self.beamsize_index:
                self.logger.info("Beamsize index = %5d" % self.beamsize_index)
                self.zoo.setBeamsize(self.beamsize_index)
                if self.beamline.upper() == "BL45XU":
                    self.logger.info("Tuning a beam position starts....")
                    self.zoo.runScriptOnBSS("BLTune")
                    self.dev.zoom.zoomOut()

        self.logger.info(
            "Beam size for raster scan= %5.2f(H) x %5.2f(V) [um^2]" % (cond['raster_hbeam'], cond['raster_vbeam']))

        # Making
        # try: self.html_maker.add_condition(cond)
        # except: print traceback.format_exc()

        # SSROX does not require measuring flux
        # Changed 2020/06/02: dose estimation is also required for SSROX measurement
        # if cond['mode'] == "ssrox":
        #     self.needMeasureFlux = False

        if self.needMeasureFlux == True:
            self.logger.debug("ZooNavigator.measureFlux is called from main routin")
            self.measureFlux(cond)
            # Recording flux value to ZOODB
            self.updateDBinfo(cond, "flux", self.phosec_meas)
        elif self.helical_debug == True:
            self.phosec_meas = 1E13  # 2019/05/24 K.Hirata

        # 2019/04/21 Measuring flux should be skipped now
        # Beamsize should be changed via BSS
        else:
            self.logger.info("Skipping measuring flux")

        # Experiment
        trayid = cond['puckid']
        pinid = cond['pinid']

        prefix = "%s-%02d" % (trayid, pinid)
        self.logger.info("Processing pin named %s" % prefix)

        # Loop measurement class initialization
        self.lm = LoopMeasurement.LoopMeasurement(self.blf, root_dir, prefix)
        self.logger.info("LoopMeasurement class has been initialized.")

        # Making directories
        # d_index was defined as 'the newest directory number' of scan??/data??.
        d_index = self.lm.prepDataCollection()
        self.logger.info("Directory preparation finished.")

        # ラップタイムを記録
        self.updateTime(cond, "meas_start")

        # Setting wavelength for schedule file
        self.lm.setWavelength(cond['wavelength'])

        # Mount position of SPACE (copy from Loopmeasurement.INOCC)
        # mount position is read from bssconfig
        self.bssconfig = BSSconfig.BSSconfig()
        # Read Cmount position from configure file
        self.mx, self.my, self.mz = self.bssconfig.getCmount()

        self.logger.info("[PROCESS] Mounting sample starts.")
        # ラップタイムの記録
        self.updateTime(cond, "mount_start")

        # ErrorCode module
        """
        SPACE_WARNING_SUSPECTED = 9001  # 存在が疑われるもの
        SPACE_WARNING_LHEAD_PUSHED = 9002  # Lheadが過剰に押された場合
        SPACE_WARNING_ROTATE_TOO_MUCH = 9003  # ヘッドが掴めなかった系
    
        # SPACE accidents
        SPACE_ACCIDENT_LHEAD_PULLED = 9997  # Lheadが引っ張られた
        SPACE_UNKNOWN_ACCIDENT = 9998  # 上記以外の未知の事故
        SPACE_ACCIDENT = 9999  # SPACEアクシデント
        """
        try:
            self.zoo.mountSample(trayid, pinid)
        except ZooMyException as ttt:
            exception_message = ttt.args[0]
            self.logger.info("Failed to mount a sample pin:%s" % ttt)
            # Accident case
            if exception_message.rfind('-1005000003') != -1:
                message = "SPACE accident occurred! Please contact a beamline scientist."
                message += "Check if 'puckid' matches in CSV file and SPACE server."
                self.logger.error(message)
                log_message = message
                # isDoneにエラーコードを持たせている→meas_record
                error_code = ErrorCode.SPACE_ACCIDENT
                # update
                # isDoneもZOODB用に入れておくことに
                self.updateDBinfo(cond, "isDone", error_code.to_db_value())
                self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
                self.updateDBinfo(cond, "log_mount", log_message)
                return

            if exception_message.rfind('-1005000004') != -1:
                message = "SPACE accident occurred! Please contact a beamline scientist.\n"
                message += "L-head value is negative in picking up the designated pin."
                self.logger.error(message)
                log_message = message
                error_code = ErrorCode.SPACE_WARNING_LHEAD_PUSHED
                # update
                # isDoneもZOODB用に入れておくことに
                self.updateDBinfo(cond, "isDone", error_code.to_db_value())
                self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
                self.updateDBinfo(cond, "log_mount", log_message)
                return

            elif exception_message.rfind('-1005100001') != -1:
                message = "'SPACE_WARNING_existense_pin_%s_%s'" % (trayid, pinid)
                self.logger.warning(message)
                error_code = ErrorCode.SPACE_WARNING_SUSPECTED
                # isDoneもZOODB用に入れておくことに
                self.updateDBinfo(cond, "isDone", error_code.to_db_value())
                # Let BSS know about this should be skipped. (reset SPACE)
                self.zoo.skipSample()
                self.logger.info("SPACE output a warning message. Next sample")
                self.updateTime(cond, "meas_end")
                self.updateDBinfo(cond, "log_mount", message)
                self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
                self.logger.info("Breaking the loop of %s-%02d" % (trayid, pinid))
                return
            elif exception_message.rfind('-1005100002') != -1:
                message = "'SPACE_WARNING_push_too_much_%s_%s'" % (trayid, pinid)
                # ここも特殊
                self.logger.warning(message)
                self.zoo.skipSample()
                error_code = ErrorCode.SPACE_WARNING_LHEAD_PUSHED
                self.updateDBinfo(cond, "isDone", error_code.to_db_value())
                self.updateDBinfo(cond, "log_mount", message)
                self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
                self.updateTime(cond, "meas_end")
                self.logger.info("SPACE output a warning message. Next sample")
                self.logger.info("Breaking the loop of %s-%02d" % (trayid, pinid))
                return
            elif exception_message.rfind('-1005100003') != -1:
                message = "'SPACE_WARNING_rotate_too_much_%s_%s'" % (trayid, pinid)
                self.logger.warning(message)
                error_code = ErrorCode.SPACE_WARNING_ROTATE_TOO_MUCH
                self.updateDBinfo(cond, "isDone", error_code.to_db_value())
                self.updateTime(cond, "meas_end")
                self.updateDBinfo(cond, "log_mount", message)
                self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
                self.zoo.skipSample()
                self.logger.info("Go to the next sample...")
                self.logger.info("SPACE output a warning message. Next sample")
                self.logger.info("Breaking the loop of %s-%02d" % (trayid, pinid))
                return
            # 220629 K.Hirata added from BSS log.
            elif exception_message.rfind('-1005100007') != -1:
                message = "'Failed to pickup the sample pin from the tray. %s_%s'" % (trayid, pinid)
                self.logger.warning(message)
                error_code = ErrorCode.SPACE_WARNING_GRAB_FAILED
                self.zoo.skipSample()
                self.updateDBinfo(cond, "isDone", error_code.to_db_value())
                self.updateDBinfo(cond, "log_mount", message)
                self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
                self.updateTime(cond, "meas_end")
                self.logger.info("SPACE output a warning message. Next sample")
                self.logger.info("Breaking the loop of %s-%02d" % (trayid, pinid))
                return
            else:
                message = "Unknown Exception: %s. Program terminates" % ttt
                self.logger.error(message)
                error_code = ErrorCode.SPACE_UNKNOWN_ACCIDENT
                self.updateDBinfo(cond, "isDone", error_code.to_db_value())
                self.updateDBinfo(cond, "log_mount", message)
                self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
                self.updateTime(cond, "meas_end")
                sys.exit()
            return

        # Succeeded
        self.logger.info("Mount is finished")
        # isMount was not used in other python scripts (2025/02/13)
        # This can be obsoleted but currently kept for compatibility
        # isMount = d_index + 1
        isMount = d_index + 1
        self.updateDBinfo(cond, "isMount", isMount)
        self.updateDBinfo(cond, "n_mount", isMount)
        # 251029 K.Hirata added
        self.updateDBinfo(cond, "data_index", d_index)
        self.updateTime(cond, "mount_end")

        # Time for waiting for the elongation
        time.sleep(self.time_for_elongation)

        # Preparation for centering
        self.dev.prepCentering()

        # Move Gonio XYZ to the previous pin
        # if the previous pin Y position moves larger than 3.0mm from
        # the initial Y position, this code resets the Y position to
        # the initial one.
        if np.fabs(self.sy - self.my) > 4.0:
            self.logger.warning("Saved Y position is so distant from the mount position: %8.3f" % self.sy)
            self.logger.warning("New value is got from mount position: %9.4f)" % self.my)
            self.sy = self.my

        # Check point of 'skipping' this loop
        if self.checkSkipped(cond) == True:
            self.logger.info("o_index=%5d %s-%s is skipped" % (o_index, cond['puckid'], cond['pinid']))
            self.lm.closeCapture()
            return

        # The goniometer moves to the saved position
        # self.num_pins が 0 の場合には、self.sx = self.mx, self.sy = self.my, self.sz = self.mz
        if self.num_pins == 0:
            self.sx, self.sy, self.sz = self.mx, self.my, self.mz

        self.logger.info("move to the save point (%9.4f %9.4f %9.4f)" % (self.sx, self.sy, self.sz))
        self.dev.gonio.moveXYZPhi(self.sx, self.sy, self.sz, 0.0)

        # Waiting warming up the pin
        if cond['warm_time'] > 0.0:
            # Rough centering will be started
            self.logger.info("Rough centering is started.")
            self.lm.roughCentering(self.backimg, cond['loopsize'], offset_angle=0.0)
            capture_name = "before_warmup.ppm"
            # Capture an image at 0.0 deg before warming
            self.dev.gonio.rotatePhi(0.0)
            self.lm.captureImage(capture_name)
            # Now warming up starts
            self.logger.info("ZOO starts warming up the loop.")
            # Recording start time
            self.stopwatch.setTime("start_warming")
            time_from_start = 1.0  # sec
            while (1):
                if time_from_start <= cond['warm_time']:
                    self.dev.gonio.rotatePhi(0.0)
                    time.sleep(0.5)
                    self.dev.gonio.rotatePhi(360.0)
                    time.sleep(0.5)
                else:
                    break
                time_from_start = self.stopwatch.calcTimeFrom("start_warming")
                self.logger.info("Warming up time: %10.2f sec" % time_from_start)
            self.logger.info("Warming up finished!!")

            # Capture after the warming up process
            self.dev.gonio.rotatePhi(0.0)
            capture_name = "after_warmup.ppm"
            self.lm.captureImage(capture_name)

        self.logger.info("[PROCESS] ZOO will start centering procedure.")

        #### Centering
        # 2015/11/21 Loop size can be set
        self.updateTime(cond, "cent_start")
        try:
            self.logger.info("ZooNavigator starts centering procedure...")
            height_add = 0.0
            self.rwidth, self.rheight = self.lm.centering(
                self.backimg, cond['loopsize'], offset_angle=cond['offset_angle'],
                height_add=height_add)
            self.center_xyz = self.dev.gonio.getXYZmm()
            self.logger.info("ZooNavigator finished centering procedure...")
            # isLoopCenter = 1
            self.updateDBinfo(cond, "isLoopCenter", 1)
            self.updateDBinfo(cond, "scan_height", self.rheight)
            self.updateDBinfo(cond, "scan_width", self.rwidth)

        # exception reason
        except ZooMyException as ttt:
            self.logger.error("ZOO detects exception in centering")
            # reason
            exception_message = ttt.args[0]
            self.logger.error("Exception message: %s" % exception_message)
            self.logger.error("Go to next sample")
            # isLoopCenter = 9999
            self.updateDBinfo(cond, "isLoopCenter", 9999)
            self.updateTime(cond, "cent_end")
            error_code = ErrorCode.CENTERING_FAILURE
            self.updateDBinfo(cond, "isDone", error_code.to_db_value())
            self.updateDBinfo(cond, "meas_record", error_code.getMessage(error_code.to_db_value()))
            # Disconnecting capture in this loop's 'capture' instance
            self.logger.info("close Capture instance")
            self.lm.closeCapture()
            return

        #### /Centering
        # Succeeded
        self.updateTime(cond, "cent_end")

        # Save Gonio XYZ to the previous pins
        self.sx, self.sy, self.sz, sphi = self.dev.gonio.getXYZPhi()

        # Capture the crystal image before experiment
        self.logger.info("ZooNavigator is capturing the 'before.ppm'")
        capture_name = "before.ppm"
        self.lm.captureImage(capture_name)

        if self.beamline.upper() == "BL45XU":
            # LN2:ON -> ZoomCap:ON
            if cond['ln2_flag'] == 1:
                # self.dev.zoom.move(2000)
                self.dev.zoom.move(3200) # by N.Mizuno @2021/03/30
                capture_name = "loop_zoom.ppm"
                self.lm.captureImage(capture_name)
                # Bukkake
                self.logger.info("LN2 will be exposed from now...")
                self.zoo.exposeLN2(20)
                time.sleep(5.0)
                capture_name = "loop_zoom_ln2.ppm"
                self.lm.captureImage(capture_name)
                self.dev.zoom.zoomOut()
            # ZoomCap:ON only (withough LN2 bukkake)
            elif cond['zoomcap_flag'] == 1:
                self.logger.info("Zoom capture will be conducted from now...")
                # self.dev.zoom.move(2000)
                self.dev.zoom.move(3200) # by N.Mizuno @2021/03/30
                capture_name = "loop_zoom.ppm"
                self.lm.captureImage(capture_name)
                self.dev.zoom.zoomOut()
            else:
                self.logger.info("Zoom capture will be skipped...")

        # Dump check and wait
        # if the routine recovers MBS/DSS status, 'False' flag
        # is received here. In this case, tuning was conducted
        # with TCS 0.1mm square. Then, beamsize should be recovered.
        if self.recoverOption == True:
            if self.dump_recov.checkAndRecover(cond['wavelength']) == False:
                # 2019/04/21 K.Hirata Skipped at BL45XU
                # self.bsc.changeBeamsizeHV(cond['raster_hbeam'],cond['raster_vbeam'])
                self.logger.info("skipping change beam size")

        # Check point of 'skipping' this loop
        if self.checkSkipped(cond) == True:
            self.logger.info("o_index=%5d %s-%s is skipped" % (o_index, cond['puckid'], cond['pinid']))
            self.lm.closeCapture()
            return

        # BL44XU: recover beamsize
        # DO NOT GET THE INFORMATION FROM BSS 
        if self.beamline.upper() == "BL44XU":
            self.zoo.setBeamsize(self.beamsize_index)

        dose_list_raw = str(cond.get("dose_list", "")).strip()
        dist_list_raw = str(cond.get("dist_list", "")).strip()
        
        if cond["mode"] in ("quick", "screening"):
            if dose_list_raw != "" or dist_list_raw != "":
                raise ZooMyException(
                    f"mode={cond['mode']} does not support dose_list/dist_list."
                )

        try:
            self.logger.info("ZooNavigator starts MODE=%s" % (cond['mode']))
            if cond['mode'] == "multi":
                self.collectMulti(trayid, pinid, prefix, cond, sphi)
            elif cond['mode'] == "helical":
                self.collectHelical(trayid, pinid, prefix, cond, sphi)
            elif cond['mode'] == "mixed":
                self.collectMixed(trayid, pinid, prefix, cond, sphi)
            elif cond['mode'] == "single":
                self.collectSingle(trayid, pinid, prefix, cond, sphi)
            elif cond['mode'] == "ssrox":
                self.collectSSROX(cond, sphi)
            elif cond['mode'] == "quick":
                self.collectQuick(trayid, pinid, prefix, cond, sphi)
            elif cond['mode'] == "screening":
                self.collectScreen(cond, sphi)
            else:
                self.logger.error("Unknown mode: %s" % cond['mode'])
                error_code = ErrorCode.UNKNOWN_MODE
                self.updateDBinfo(cond, "isDone", error_code.to_db_value())
                self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
                self.updateTime(cond, "meas_end")
                return

        except BeamDumpRecoveredException as e:
            self.logger.warning(f"[BeamDump] Caught BeamDumpRecoveredException: {str(e)}")
            self.logger.warning(f"[BeamDump] Remaining procedures for this pin are skipped due to beam dump recovery.")
            try:
                self.lm.closeCapture()
            except Exception:
                self.logger.error("[BeamDump] Failed to close Capture instance after beam dump recovery.", exc_info=True)
            try: 
                self.zoo.dismountCurrentPin()
            except Exception:
                self.logger.error("[BeamDump] Failed to dismount current pin after beam dump recovery.", exc_info=True)
            return

        self.num_pins += 1

        # 正常終了したときの処理 (isDone, meas_endは各関数内で管理する)
        self.logger.info("End of data collection from this 'cond'")

    def finishZoo(self):
        open(os.path.join(os.environ["HOME"], ".zoo_current"), "w").write("%s %s finished\n" \
                                                                          % (self.name, self.root_dir))

    def _parse_series_like_text(self, value):
        """
        UserESA が出力する dose_list / dist_list を list[float] に変換する。
        許容例:
          ""            -> []
          "5"           -> [5.0]
          "[5, 10, 20]" -> [5.0, 10.0, 20.0]
        """
        if value is None:
            return []
    
        s = str(value).strip()
        if s == "" or s.lower() == "nan":
            return []
    
        # 角括弧を除去
        if s.startswith("[") and s.endswith("]"):
            s = s[1:-1].strip()
    
        if s == "":
            return []
    
        return [float(x.strip()) for x in s.split(",") if x.strip() != ""]    

    def _build_dc_condition_list(self, cond):
        """
        data collection 用の条件リストを返す。
        返り値: list[dict]  各dictは {"dose": ..., "dist": ...}
        """
        dose_list = self._parse_series_like_text(cond.get("dose_list", ""))
        dist_list = self._parse_series_like_text(cond.get("dist_list", ""))
    
        # dist_list only は不正
        if len(dose_list) == 0 and len(dist_list) > 0:
            raise ZooMyException("dist_list only is invalid. dose_list is required.")
    
        # 通常運用
        if len(dose_list) == 0:
            return [{
                "dose": float(cond["dose_ds"]),
                "dist": float(cond["dist_ds"]),
            }]
    
        # mode 制約
        if cond["mode"] in ("multi", "mixed", "ssrox"):
            if len(dose_list) > 1 or len(dist_list) > 1:
                raise ZooMyException(
                    f"mode={cond['mode']} does not allow multiple dose_list/dist_list values."
                )
    
        # dose_list only
        if len(dist_list) == 0:
            return [
                {"dose": dose, "dist": float(cond["dist_ds"])}
                for dose in dose_list
            ]
    
        # dose_list + dist_list
        if len(dose_list) != len(dist_list):
            raise ZooMyException(
                f"dose_list and dist_list length mismatch in ZooNavigator: "
                f"{len(dose_list)} vs {len(dist_list)}"
            )
    
        return [
            {"dose": dose, "dist": dist}
            for dose, dist in zip(dose_list, dist_list)
        ]

    def collectMulti(self, trayid, pinid, prefix, cond, sphi):
        o_index = cond['o_index']

        # Multiple crystal mode
        # For multiple crystal : 2D raster
        # if centering was skipped this is required
        self.lm.raster_start_phi = sphi

        scan_id = "2d"
        scan_mode = "2D"
        scanv_um = self.rheight
        scanh_um = self.rwidth
        vstep_um = cond['raster_vbeam']
        hstep_um = cond['raster_hbeam']

        # preferred raster scan step
        if self.isSpecialRasterStep: self.setSpecialRasterStepFromBeamsize(cond)

        raster_schedule, raster_path = self.lm.rasterMaster(scan_id, scan_mode, self.center_xyz,
                                                            scanv_um, scanh_um, vstep_um, hstep_um,
                                                            sphi, cond)
        # To catch a detailed exception
        self.updateTime(cond, "raster_start")
        try:
            self.zoo.doRaster(raster_schedule)
            self.waitTillReadyWithBeamDumpCheck(cond, job_name="raster_2d")
        except BeamDumpRecoveredException as e:
            raise e
        except ZooMyException as tttt:
            error_code = ErrorCode.RASTER_SCAN_FAILURE_MEASUREMENT
            self.updateDBinfo(cond, "isDone", error_code.to_db_value())
            self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
            self.updateTime(cond, "raster_end")
            self.updateTime(cond, "meas_end")
            raise Exception("Raster scan by BSS failed.")

        # Recording time
        isRaster = 1
        self.updateDBinfo(cond, "isRaster", isRaster)
        self.updateTime(cond, "raster_end")

        # Analyzing raster scan results
        try:
            glist = []
            cxyz = self.sx, self.sy, self.sz
            scan_id = self.lm.prefix

            # getSortedCryList copied from HEBI.py
            # Size of crystals?
            cxyz = 0, 0, 0
            ahm = AnaHeatmap.AnaHeatmap(raster_path)
            min_score = cond['score_min']
            max_score = cond['score_max']
            ahm.setMinMax(min_score, max_score)

            # Crystal size setting
            cry_size_mm = cond['cry_max_size_um'] / 1000.0  # [mm]
            # Analyze heatmap and get crystal list
            crystal_array = ahm.searchMulti(scan_id, cry_size_mm)
            crystals = CrystalList.CrystalList(crystal_array)
            glist = crystals.getSortedPeakCodeList()

            # Limit the number of crystals
            maxhits = cond['maxhits']
            if len(glist) > maxhits:
                glist = glist[:maxhits]

            # number of found crystals
            n_crystals = len(glist)
            self.updateDBinfo(cond, "nds_multi", n_crystals)

            # Writing down the goniometer coordinate list
            gfile = open("%s/collected.dat" % self.lm.raster_dir, "w")
            gfile.write("# Found crystals = %5d\n" % n_crystals)
            for gxyz in glist:
                x, y, z = gxyz
                gfile.write("%8.4f %8.4f %8.4f\n" % (x, y, z))

            gfile.close()

        # Raster scan analysis failed.
        except ZooMyException as tttt:
            logstring = tttt.args[0]
            self.logger.warning(f"Raster scan failed: {logstring}")
            # isDone, meas_record にエラーコードを入れる
            error_code = ErrorCode.RASTER_SCAN_FAILURE_ANALYSIS
            self.updateDBinfo(cond, "isDone", error_code.to_db_value())
            self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
            self.updateDBinfo(cond, "nds_multi", 0)
            # end_time も入れておく
            self.updateTime(cond, "raster_end")
            self.updateTime(cond, "meas_end")
            # Disconnecting capture in this loop's 'capture' instance
            self.logger.info("Disconnecting capture")
            self.lm.closeCapture()
            return

        # No crystal was found
        if len(glist) == 0:
            self.logger.warning("Skipping this loop!!")
            # isDone, meas_record にエラーコードを入れる
            error_code = ErrorCode.RASTER_SCAN_NO_CRYSTAL
            self.updateDBinfo(cond, "isDone", error_code.to_db_value())
            self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
            self.updateDBinfo(cond, "nds_multi", 0)
            # end_time も入れておく
            self.updateTime(cond, "raster_end")
            self.updateTime(cond, "meas_end")
            # Disconnecting capture in this loop's 'capture' instance
            self.logger.warning("Disconnecting capture")
            self.lm.closeCapture()
            return

        # Data collection
        time.sleep(0.1)
        #data_prefix = "%s-%02d-multi" % (trayid, pinid)
        data_prefix = "multi"

        # Photon flux is extracted from beamsize.config
        if self.phosec_meas == 0.0:
            beamsizeconf = BeamsizeConfig.BeamsizeConfig()
            flux = beamsizeconf.getFluxAtWavelength(cond['ds_hbeam'], cond['ds_vbeam'], cond['wavelength'])
            self.logger.info("Flux value is read from beamsize.conf: %5.2e" % flux)
        else:
            flux = self.phosec_meas
            # loggerにbeam size と Fluxを書き込む
            self.logger.info(f"Flux value is read from phosec: {flux:5.2e}")
            # beam size はそれぞれ小数点以下1桁まで記載する
            # cond['ds_hbeam], cond['ds_vbeam'] は小数点以下1桁まで記載する
            self.logger.info(f"Beam size is read from config: {cond['ds_hbeam']:.1f} x {cond['ds_vbeam']:.1f} um")
            
        # For dose estimation
        # self.loggerにbeam size と Fluxを書き込む
        self.logger.info(f"Flux value is read from phosec: {flux:5.2e}")
        # beam size はそれぞれ小数点以下1桁まで記載する
        # cond['ds_hbeam], cond['ds_vbeam'] は小数点以下1桁まで記載する
        self.logger.info(f"Beam size is read from config: {cond['ds_hbeam']:.1f}um x {cond['ds_vbeam']:.1f} um")

        # Generate Schedule file
        multi_sch = self.lm.genMultiSchedule(sphi, glist, cond, flux, prefix=data_prefix)

        time.sleep(0.1)

        # ds_start
        self.updateTime(cond, "ds_start")
        self.zoo.doDataCollection(multi_sch)
        self.waitTillReadyWithBeamDumpCheck(cond, job_name="data_collection_multi")
        self.updateTime(cond, "ds_end")
        self.updateDBinfo(cond, "isDS", 1)

        # Writing CSV file for data processing
        sample_name = cond['sample_name']
        prefix = "%s-%02d" % (trayid, pinid)
        root_dir = cond['root_dir']
        self.data_proc_file.write("%s/_kamoproc/%s/,%s,no\n" % (root_dir, prefix, sample_name))
        self.data_proc_file.flush()

        # end of measurement
        self.updateDBinfo(cond, "isDone", 1)
        self.updateTime(cond, "meas_end")
        self.logger.info("Disconnecting capture")
        self.lm.closeCapture()
        # end of collectMulti

    # Collect quick
    # めっちゃ速い測定
    def collectQuick(self, trayid, pinid, prefix, cond, sphi):
        o_index = cond['o_index']

        # Current position
        self.sx, self.sy, self.sz, sphi = self.dev.gonio.getXYZPhi()

        # Data collection
        time.sleep(0.1)
        data_prefix = "%s-%02d-quick" % (trayid, pinid)

        # Photon flux is extracted from beamsize.config
        if self.phosec_meas == 0.0:
            beamsizeconf = BeamsizeConfig.BeamsizeConfig()
            flux = beamsizeconf.getFluxAtWavelength(cond['ds_hbeam'], cond['ds_vbeam'], cond['wavelength'])
            self.logger.info("Flux value is read from beamsize.conf: %5.2e" % flux)
        else:
            flux = self.phosec_meas
            # loggerにbeam size と Fluxを書き込む
            self.logger.info(f"Flux value is read from phosec: {flux:5.2e}")
            # beam size はそれぞれ小数点以下1桁まで記載する
            # cond['ds_hbeam], cond['ds_vbeam'] は小数点以下1桁まで記載する
            self.logger.info(f"Beam size is read from config: {cond['ds_hbeam']:.1f} x {cond['ds_vbeam']:.1f} um")
            
        # For dose estimation
        # self.loggerにbeam size と Fluxを書き込む
        self.logger.info(f"Flux value is read from phosec: {flux:5.2e}")
        # beam size はそれぞれ小数点以下1桁まで記載する
        # cond['ds_hbeam], cond['ds_vbeam'] は小数点以下1桁まで記載する
        self.logger.info(f"Beam size is read from config: {cond['ds_hbeam']:.1f}um x {cond['ds_vbeam']:.1f} um")

        # Generate Schedule file
        glist=[]
        # current position をglistに追加
        glist.append([self.sx, self.sy, self.sz])
        multi_sch = self.lm.genMultiSchedule(sphi, glist, cond, flux, prefix=data_prefix)

        time.sleep(0.1)

        # ds_start
        self.updateTime(cond, "ds_start")
        self.zoo.doDataCollection(multi_sch)
        self.waitTillReadyWithBeamDumpCheck(cond, job_name="data_collection_multi")
        # ds_end
        self.updateTime(cond, "ds_end")
        self.updateDBinfo(cond, "isDS", 1)
        self.updateDBinfo(cond, "isDone", 1)
        # measurement finished
        self.updateTime(cond, "meas_end")

        # Writing CSV file for data processing
        sample_name = cond['sample_name']
        prefix = "%s-%02d" % (trayid, pinid)
        root_dir = cond['root_dir']
        self.data_proc_file.write("%s/_kamoproc/%s/,%s,no\n" % (root_dir, prefix, sample_name))
        self.data_proc_file.flush()

        self.logger.info("Disconnecting capture")
        self.lm.closeCapture()

    def _run_single_dc_loop(self, cond, sphi, glist, flux, data_prefix="single"):
        """
        single mode の data collection 実行部。
        dose_list / dist_list が有効な場合は、その条件数ぶんループする。
        通常運用では 1 回だけ実行する。
        """
        dc_list = self._build_dc_condition_list(cond)

        self.logger.info(
            f"[single-dc-loop] number of data collections = {len(dc_list)}"
        )

        for i_dc, dc in enumerate(dc_list):
            cond_local = cond.copy()
            cond_local["dose_ds"] = dc["dose"]
            cond_local["dist_ds"] = dc["dist"]

            prefix_local = f"{data_prefix}_{i_dc:02d}"

            self.logger.info(
                f"[single-dc-loop] #{i_dc+1}: prefix={prefix_local} "
                f"dose_ds={cond_local['dose_ds']} dist_ds={cond_local['dist_ds']}"
            )

            multi_sch = self.lm.genMultiSchedule(
                sphi,
                glist,
                cond_local,
                flux,
                prefix=prefix_local,
            )

            self.zoo.doDataCollection(multi_sch)
            self.waitTillReadyWithBeamDumpCheck(cond, job_name=f"data_collection_single_{i_dc:02d}")

    # Collect single
    def collectSingle(self, trayid, pinid, prefix, cond, sphi):
        o_index = cond['o_index']

        # 2D raster
        # if centering was skipped this is required
        self.lm.raster_start_phi = sphi

        scan_id = "2d"
        scan_mode = "2D"
        scanv_um = self.rheight
        scanh_um = self.rwidth
        vstep_um = cond['raster_vbeam']
        hstep_um = cond['raster_hbeam']

        # copied from ZOO45XU
        if self.isSpecialRasterStep: self.setSpecialRasterStepFromBeamsize(cond)

        schfile, raspath = self.lm.rasterMaster(scan_id, scan_mode, self.center_xyz,
                                                scanv_um, scanh_um, vstep_um, hstep_um, sphi, cond)

        # time for start raster scan
        self.updateTime(cond, "raster_start")
        self.logger.debug("[PROCESS] ZOO starts raster scan..")
        self.zoo.doRaster(schfile)
        self.waitTillReadyWithBeamDumpCheck(cond, job_name="raster_2d")
        self.updateTime(cond, "raster_end")
        # Flag on
        self.updateDBinfo(cond, "isRaster", 1)
        self.logger.info("Raster scan has been finished. Analyzing the result...")

        # Raster scan results and determine the vertical scan point
        try:
            glist = []
            scan_id = self.lm.prefix

            # Analyze heatmap and get crystal list
            self.logger.info("SHIKA heatmap will be analyzed from now..")
            ahm = AnaHeatmap.AnaHeatmap(raspath)
            min_score = cond['score_min']
            max_score = cond['score_max']
            ahm.setMinMax(min_score, max_score)
            crystal_array = ahm.searchPixelBunch(scan_id, naname_include=True)
            n_crystals = len(crystal_array)
            self.logger.info("SHIKA heatmap has been analyzed. %d crystals were found." % (n_crystals))

            if len(crystal_array) == 0:
                self.logger.info("No crystals were found on this loop. Break a main loop.")
                self.logger.info("Skipping this loop: diffraction based centering loop.")
                # isDone, meas_record にエラーコードを入れる
                error_code = ErrorCode.DATA_COLLECTION_NO_CRYSTAL
                self.updateDBinfo(cond, "isDone", error_code.to_db_value())
                self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
                # end_time
                self.updateTime(cond, "raster_end")
                self.updateTime(cond, "meas_end")
                # Disconnecting capture in this loop's 'capture' instance
                self.logger.info("Disconnecting capture")
                self.lm.closeCapture()
                return

            crystals = CrystalList.CrystalList(crystal_array)
            raster_cxyz = crystals.getBestCrystalCode()

            ###############################################
            # all ID beamlines : okay for using this function
            def getRescanLeftDist(index):
                gaburiyoru_h_length = 10.0  # [um]
                gaburiyoru_mm = gaburiyoru_h_length / 1000.0  # [mm]
                y_abs = float(index) * gaburiyoru_mm
                return -1.0 * y_abs

            ##############################################
            self.logger.info("Vertical scan will be started.\n")
            initial_left_y = raster_cxyz[1]
            vertical_index = 0
            final_cxyz = 0, 0, 0
            # Vertical scan loop till the crystal is found
            n_try = 5
            while (True):
                self.logger.info("Vertical scan loop..")
                # Vertical scan
                phi_lv = sphi + 90.0
                v_prefix = "v%02d" % vertical_index
                step_diff = getRescanLeftDist(vertical_index)
                mod_y = initial_left_y + step_diff
                mod_xyz = raster_cxyz[0], mod_y, raster_cxyz[2]
                self.logger.info(
                    "Left v scan is started at %9.4f %9.4f %9.4f" % (mod_xyz[0], mod_xyz[1], mod_xyz[2]))
                scan_mode = "Vert"
                scanv_um = 1000.0
                scanh_um = 10.0
                vstep_um = cond['raster_vbeam'] / 2.0
                hstep_um = cond['raster_hbeam']
                ###
                exp_origin = cond['exp_raster']
                att_origin = cond['att_raster']

                vert_velocity = vstep_um / exp_origin
                if vert_velocity > self.limit_of_vert_velocity:
                    exp_mod = vstep_um / self.limit_of_vert_velocity
                else:
                    exp_mod = exp_origin
                # Attenuation factor should be more for 'longer' exposure time
                factor_increase_exp = exp_mod / exp_origin
                # If the exposure time was modified because of the vertical scan speed..
                if factor_increase_exp != 1.0:
                    # DB information should be overwritten
                    cond['exp_raster'] = exp_mod
                    self.logger.info(
                        "Exposure time is changed from %8.3f [sec] to %8.3f [sec]\n" % (exp_origin, exp_mod))
                    # Attenuation factor in [%]
                    att_raster = att_origin / factor_increase_exp
                    self.logger.info(
                    "Attenuation %8.3f [percent] is replaced by %8.3f [percent]\n" % (att_origin, att_raster))
                    cond['att_raster'] = att_raster
                # Now preparation of raster scan
                schfile, raspath = self.lm.rasterMaster(v_prefix, "Vert", mod_xyz,
                                                        scanv_um, scanh_um, vstep_um, hstep_um, phi_lv, cond)
                self.zoo.doRaster(schfile)
                self.waitTillReadyWithBeamDumpCheck(cond, job_name="raster_2d")

                try:
                    # Final analysis for vertical scan
                    # Analyze heatmap and get crystal list
                    self.logger.info("Analyzing the vertical scan...")
                    ahm = AnaHeatmap.AnaHeatmap(raspath)
                    # Minimum score is set to 3
                    min_score = 5
                    max_score = cond['score_max']
                    ahm.setMinMax(min_score, max_score)
                    crystal_array = ahm.searchPixelBunch(v_prefix, naname_include=True)
                    self.logger.info("Number of found crystlas... %5d" % len(crystal_array))

                    crystals = CrystalList.CrystalList(crystal_array)
                    final_cxyz = crystals.getBestCrystalCode()
                # もしかしてここもExceptionで結晶が検出されないことを判定しているのか。
                # いつか修正したい
                except BeamDumpRecoveredException:
                    raise
                except Exception as e:
                    self.logger.warning("Analyze vertical scans failed.\n")
                    self.logger.warning("ZN.collectSingle: Left vertical scan analysis failed.")
                    self.logger.error("ERROR", exc_info=True)
                    vertical_index += 1
                    if vertical_index > n_try:
                        self.logger.info("Failed to find crystal in vertical scan.")
                        self.logger.info("Skipping this loop: diffraction based centering loop.")
                        # isDone, meas_record にエラーコードを入れる
                        error_code = ErrorCode.DATA_COLLECTION_NO_CRYSTAL
                        self.updateDBinfo(cond, "isDone", error_code.to_db_value())
                        self.updateDBinfo(cond, "meas_record", ErrorCode.getMessage(error_code.to_db_value()))
                        # end_time
                        comment=f"Vertical scan failed after {n_try} trials..."
                        self.updateTime(cond, "raster_end")
                        self.updateTime(cond, "meas_end")
                        # Disconnecting capture in this loop's 'capture' instance
                        self.logger.info("Disconnecting capture")
                        self.lm.closeCapture()
                        return
                    else:
                        continue
                if final_cxyz[0] != 0.0:
                    break

            # raster_end
            self.updateTime(cond, "raster_end")
            glist.append(final_cxyz)
            # Writing down the goniometer coordinate list
            gfile = open("%s/final_code.dat" % self.lm.raster_dir, "w")
            gfile.write("%8.4f %8.4f %8.4f\n" % (raster_cxyz[0], raster_cxyz[1], raster_cxyz[2]))
            gfile.close()

        # Raster scan failed
        except ZooMyException as message:
            self.logger.info("Caught error: %s " % message)
            self.logger.info("Skipping this loop: diffraction based centering loop.")
            # isDone, meas_record にエラーコードを入れる
            error_code = ErrorCode.RASTER_SCAN_UNKNOWN_ERROR
            self.updateDBinfo(cond, "isDone", error_code.to_db_value())
            self.updateDBinfo(cond, "meas_record", error_code.to_db_value())
            # comment
            comment = f"Raster scan failed in inknown reasons: {message}"
            self.updateTime(cond, "raster_end")
            self.updateTime(cond, "meas_end")
            # Disconnecting capture in this loop's 'capture' instance
            self.logger.info("Disconnecting capture")
            self.lm.closeCapture()
            return

        # Data collection
        # Why is this wait required?
        time.sleep(0.1)
        data_prefix = "single"

        # Dose to limit exposure time
        self.logger.info("KUMA will be called from now!!")

        # Photon flux is extracted from beamsize.config
        if self.phosec_meas == 0.0:
            beamsizeconf = BeamsizeConfig.BeamsizeConfig()
            flux = beamsizeconf.getFluxAtWavelength(cond['ds_hbeam'], cond['ds_vbeam'], cond['wavelength'])
            self.logger.info("Flux value is read from beamsize.conf: %5.2e." % flux)
            # self.logger.info()
        else:
            flux = self.phosec_meas
            self.logger.info(
                "Single: Beam size = %5.2f %5.2f um Measured flux : %5.2e" % (cond['ds_hbeam'], cond['ds_vbeam'], flux))

        # data collection loop (single / multiple conditions)
        time.sleep(0.1)
        
        self.updateTime(cond, "ds_start")
        self.logger.info("Now ZOO starts single data collection loop.")
        
        self._run_single_dc_loop(cond, sphi, glist, flux, data_prefix=data_prefix)
        
        self.updateTime(cond, "ds_end")
        self.updateDBinfo(cond, "isDS", 1)
        self.updateDBinfo(cond, "isDone", 1)
        self.updateTime(cond, "meas_end")
        self.logger.info("Now ZOO finishes single data collection loop.")

        # Data proc
        sample_name = cond['sample_name']
        root_dir = cond['root_dir']
        self.data_proc_file.write("%s/_kamoproc/%s/,%s,no\n" % (root_dir, prefix, sample_name))
        self.data_proc_file.flush()

        # Disconnecting capture in this loop's 'capture' instance
        self.logger.info("Disconnecting capture")
        self.lm.closeCapture()

    # collectSingle

    # 2018/04/13 modified for DB-based measurement
    # 2018/12/15 modified for stop watching
    def collectHelical(self, trayid, pinid, prefix, cond, sphi):
        o_index = cond['o_index']
        # Beamsize
        self.logger.info("now moving to the beam size to raster scan...")
        self.logger.info("beam size should be changed by BSS")
        # self.bsc.changeBeamsizeHV(cond['raster_hbeam'],cond['raster_vbeam'])

        # Initial 2D scan
        scan_id = "2d"
        gxyz = self.sx, self.sy, self.sz
        # Scan step is set to the same to the beam size
        # Experimental settings
        scan_mode = "2D"
        scanv_um = self.rheight
        scanh_um = self.rwidth
        vstep_um = cond['raster_vbeam']
        hstep_um = cond['raster_hbeam']

        # Detailed raster with larger beam size
        # copied from ZOO45XU 2025/02/27 10:00AM K. Hirata
        if self.isSpecialRasterStep: self.setSpecialRasterStepFromBeamsize(cond)

        schfile, raspath = self.lm.rasterMaster(scan_id, scan_mode, self.center_xyz,
                                                scanv_um, scanh_um, vstep_um, hstep_um,
                                                sphi, cond)

        # raster_start
        self.updateTime(cond, "raster_start")
        self.zoo.doRaster(schfile)
        self.waitTillReadyWithBeamDumpCheck(cond, job_name="raster_2d")
        # raster_end
        self.updateTime(cond, "raster_end")
        # Flag on
        self.updateDBinfo(cond, "isRaster", 1)

        # photon flux
        if self.phosec_meas == 0.0:
            beamsizeconf = BeamsizeConfig.BeamsizeConfig()
            flux = beamsizeconf.getFluxAtWavelength(cond['ds_hbeam'], cond['ds_vbeam'], cond['wavelength'])
            self.logger.info("Flux value is read from beamsize.conf: %5.2e" % flux)
        else:
            flux = self.phosec_meas
            self.logger.info("Helical: Beam size = %5.2f %5.2f um Measured flux : %5.2e" % (
                cond['ds_hbeam'], cond['ds_vbeam'], flux))

        # HEBI instance
        hebi = HEBI.HEBI(
            self.zoo,
            self.lm,
            self.stopwatch,
            flux,
            wait_ready_func=self.waitTillReadyWithBeamDumpCheck,
        )

        # Log for dose list
        dose_dist_list = hebi.getDoseDistList(cond)
        for dose, dist in dose_dist_list:
            self.logger.info(f"dose/dist for helical data collection: dose={dose}, dist={dist}")
        
        n_crystals = 0
        try:
            self.updateTime(cond, "ds_start")
            # Processing all found crystals for helical data collections
            n_crystals = hebi.mainLoop(raspath, scan_id, sphi, cond, precise_face_scan=False)
            if n_crystals > 0:
                self.updateDBinfo(cond, "nds_helical", n_crystals)
                # Data proc
                sample_name = cond['sample_name'] 
                root_dir = cond['root_dir']
                self.data_proc_file.write("%s/_kamoproc/%s/,%s,no\n" % (root_dir, prefix, sample_name))
                self.data_proc_file.flush()
                # Log file for time stamp
                self.updateTime(cond, "ds_end")
                self.logger.info("Helical data collection ended.")
                # meas_end
                self.updateDBinfo(cond, "isDS", 1)
                self.updateDBinfo(cond,"isDone", 1)
                self.updateTime(cond, "meas_end")
            else:
                self.logger.info("No crystals were found in HEBI.")
                # isDone, meas_record にエラーコードを入れる
                error_code = ErrorCode.DATA_COLLECTION_NO_CRYSTAL
                self.updateDBinfo(cond, "isDone", error_code.to_db_value())
                self.updateDBinfo(cond, "meas_record", error_code.to_db_value())
                self.updateTime(cond, "ds_end")
                # meas_end
                self.updateTime(cond, "meas_end")
        # Unknown exception captured
        except BeamDumpRecoveredException as e:
            raise e
        except Exception as e:
            self.logger.info("ZooNavigator.collectHelical failed.")
            # isDone, meas_record にエラーコードを入れる
            error_code = ErrorCode.DATA_COLLECTION_UNKNOWN_ERROR
            self.updateDBinfo(cond, "isDone", error_code.to_db_value()) 
            self.updateDBinfo(cond, "meas_record", error_code.to_db_value())
            # end_time
            self.updateTime(cond, "ds_end")
            # meas_end
            self.updateTime(cond, "meas_end")

        self.lm.closeCapture()
        self.logger.info("Return to the main loop of 'process'")

    def collectMixed(self, trayid, pinid, prefix, cond, sphi):
        # Pin index
        o_index = cond['o_index']
        # Beamsize
        self.logger.info("now moving to the beam size to raster scan...")
        # Specific code for BL41XU and obsoleted temporally on 2019/06/03
        # self.bsc.changeBeamsizeHV(cond['raster_hbeam'], cond['raster_vbeam'])

        # Initial 2D scan 
        scan_id = "2d"
        gxyz = self.sx, self.sy, self.sz

        # Scan step is set to the same to the beam size
        # Experimental settings
        scan_mode = "2D"
        scanv_um = self.rheight
        scanh_um = self.rwidth
        vstep_um = cond['raster_vbeam']
        hstep_um = cond['raster_hbeam']

        # copied from ZOO45XU 2025/02/27 10:00AM K. Hirata
        if self.isSpecialRasterStep: self.setSpecialRasterStepFromBeamsize(cond)

        schfile, raspath = self.lm.rasterMaster(scan_id, scan_mode, self.center_xyz,
                                                scanv_um, scanh_um, vstep_um, hstep_um,
                                                sphi, cond)
        # Raster start
        self.updateTime(cond, "raster_start")
        self.zoo.doRaster(schfile)
        self.waitTillReadyWithBeamDumpCheck(cond, job_name="raster_2d")
        self.updateDBinfo(cond, "isRaster", 1)
        self.updateTime(cond, "raster_end")

        # HITO instance
        hito = DiffscanMaster.HITO(self.zoo, self.lm, sphi, self.phosec_meas, wait_ready_func=self.waitTillReadyWithBeamDumpCheck)
        # Set the time limit for data collection from a pin.
        self.updateTime(cond, "ds_start")
        # HITO data collection time [mins] -> currently limited to 15 minutes.
        hito.setTimeLimit(15.0)
        try:
            n_datasets = hito.sokuteiSuru(raspath, cond, prefix)
            # isDS = 1
            self.updateDBinfo(cond, "isDS", 1)
            self.updateDBinfo(cond, "isDone", 1)
        except BeamDumpRecoveredException as e:
            raise e
        except Exception as e:
            self.logger.info(e.args[0])
            message = f"Data collection failed in unknown reasons: {e.args[0]}"
            self.updateTime(cond, "ds_end")
            error_code = ErrorCode.DATA_COLLECTION_UNKNOWN_ERROR
            self.updateDBinfo(cond, "isDone", error_code.to_db_value())

        # Wrong information but update the zoo.db
        # hitoから情報を得るか、あちらで登録することにする
        self.updateDBinfo(cond, "nds_multi", n_datasets)
        self.updateDBinfo(cond, "nds_helical", n_datasets)
        self.updateDBinfo(cond, "nds_helpart", n_datasets)

        # Ending procedure of 'mixed' mode.
        self.lm.closeCapture()

        # Log file for time stamp
        self.updateTime(cond, "ds_end")
        if n_datasets == 0:
            self.updateTime(cond, "meas_end")
        else:
            self.updateTime(cond, "meas_end")
        self.logger.info("mixed end")

    # 2020/06/02 Major revision in order to activate this function for BL45XU.
    def collectSSROX(self, cond, sphi):
        # Pin index
        o_index = cond['o_index']
        trayid = cond['puckid']
        pinid = cond['pinid']
        prefix = "%s-%02d" % (trayid, pinid)
        scan_id = "ssrox"

        # measured flux
        self.logger.info("SSROX schedule file preparation")
        raster_schedule, raster_path = self.lm.prepSSROX(scan_id, self.center_xyz, sphi, cond, self.phosec_meas)
        self.logger.info("ZOO has finished SSROX preparation.")
        # ds_start
        self.updateTime(cond, "ds_start")

        # Do the raster scan with rotation
        self.zoo.doRaster(raster_schedule)
        self.waitTillReadyWithBeamDumpCheck(cond, job_name="ssrox")
        # ds_end
        self.updateTime(cond, "ds_end")
        self.updateDBinfo(cond, "isDS", 1)
        self.updateDBinfo(cond, "isDone", 1)
        # meas_end
        self.updateTime(cond, "meas_end")
        self.logger.info("Disconnecting capture")
        self.lm.closeCapture()

    # この関数はほぼ使っていないので適当に修正した 2025/02/13
    def collectScreen(self, cond, sphi): 
        # Pin index
        o_index = cond['o_index']
        trayid = cond['puckid']
        pinid = cond['pinid']
        prefix = "%s-%02d" % (trayid, pinid)

        # Multiple crystal mode
        # For multiple crystal : 2D raster
        # if centering was skipped this is required
        self.lm.raster_start_phi = sphi
        scan_id = "2d"
        scan_mode = "2D"
        scanv_um = self.rheight
        scanh_um = self.rwidth
        vstep_um = cond['raster_vbeam']
        hstep_um = cond['raster_hbeam']

        # Full frame scan : roi_index = 0
        raster_schedule, raster_path = self.lm.rasterMaster(scan_id, scan_mode, cond['raster_vbeam'],
                                                            cond['raster_hbeam'], scanv_um,
                                                            scanh_um, vstep_um, hstep_um, self.center_xyz, sphi,
                                                            att_idx=self.att_idx, distance=cond['dist_raster'],
                                                            exptime=cond['exp_raster'], roi_index=0)

        # raster_start
        self.updateTime(cond, "raster_start")
        self.zoo.doRaster(raster_schedule)
        self.waitTillReadyWithBeamDumpCheck(cond, job_name="raster_2d_screen")
        self.updateTime(cond, "raster_end")
        # Flag on
        self.updateDBinfo(cond, "isRaster", 1)

        # Analyzing raster scan results
        try:
            glist = []
            cxyz = self.sx, self.sy, self.sz
            scan_id = self.lm.prefix
            # Crystal size setting
            raster_hbeam = cond['raster_hbeam']
            raster_vbeam = cond['raster_vbeam']

            # getSortedCryList copied from HEBI.py
            # Size of crystals?
            cxyz = 0, 0, 0
            ahm = AnaHeatmap.AnaHeatmap(raster_path)
            min_score = cond['score_min']
            max_score = cond['score_max']
            ahm.setMinMax(min_score, max_score)

            # Crystal size setting
            cry_size_mm = cond['cry_max_size_um'] / 1000.0  # [mm]
            # Analyze heatmap and get crystal list
            crystal_array = ahm.searchMulti(scan_id, cry_size_mm)
            crystals = CrystalList.CrystalList(crystal_array)
            glist = crystals.getSortedPeakCodeList()

            # Writing down the goniometer coordinate list
            gfile = open("%s/crystal_candidates.dat" % self.lm.raster_dir, "w")
            gfile.write("# Found crystals = %5d\n" % n_crystals)
            for gxyz in glist:
                x, y, z = gxyz
                gfile.write("%8.4f %8.4f %8.4f\n" % (x, y, z))
            gfile.close()
            # isDS, meas_record, isDone
            n_crystals = len(glist)
            self.updateDBinfo(cond, "nds_multi", n_crystals)
            self.updateDBinfo(cond, "isDS", 1)
            # error code
            error_code = ErrorCode.SUCCESS
            self.updateDBinfo(cond, "meas_record", error_code.to_db_value())
            self.updateDBinfo(cond, "isDone", 1)
            # end_time
            #self.updateTime(cond, "meas_end", comment="Measurement normally finished")

        except ZooMyException as tttt:
            self.logger.warning("Skipping this loop!!")
            # logging
            logstr = f"Raster scan failed during analysis: {tttt.args[0]}"
            # isDone, meas_record にエラーコードを入れる
            self.updateDBinfo(cond, "isDone", 4444)
            self.updateDBinfo(cond, "meas_record", 4444)
            # end_time
            self.updateTime(cond, "raster_end")
            #self.updateTime(cond, "meas_end", comment="Raster scan failed during analysis")

            # Disconnecting capture in this loop's 'capture' instance
            self.logger.warning("Disconnecting capture")
            self.lm.closeCapture()
            return
