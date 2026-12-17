# Decision log

長期的に残す設計・仕様の選択理由を記録する。作業進捗、open/closed、中断状態は、現在は
zoo-hubのwork-item systemで管理する。Issueは任意の補助的な課題共有手段である。新しい
ADR制度は導入しない。以下の過去項目にあるIssue中心の記述はhistorical decisionとして保持し、
後続のwork-item decisionが現在の運用を置き換える。

追加時は日付、判断、背景・理由、検討した代替案、影響、関連Issue/PRを短く記す。判断を変更する場合は新しい項目から以前の項目を参照し、過去の理由を消さない。

## 2026-09-10：独立cloneと状態の正本

**判断:** 各端末は独立cloneを使い、コード・共通知識はGit、作業状態はIssueに集約する。branchは作業コード、PRはmainへの統合、handoffはcheckpoint時点の再開情報とする。

**理由:** 複数端末・人・AIが参加するため、同じworking treeや人間の記憶への依存を避ける。状態の複製による食い違いを防ぐ。

**代替案:** working treeの共有、文書・Project・handoffそれぞれでの独立した進捗管理。

**影響:** handoffには独立した完了状態を持たせない。初期段階では`handoffs/open/`と`archive/`を作らず、不要になった記録はGit履歴へ残す。

## 2026-09-10：PAUSEDを通常運用にする

**判断:** 未完成でも作業branchへcheckpointとhandoffをcommit・pushし、openなIssueの`paused`表示と再開先リンクから再開する。

**理由:** ビームラインの開発・実機試験は時間切れで中断することが多い。一週間後や別端末でも、最初から調査せず続けられる必要がある。

**代替案:** 完成までローカルに保持する、stashだけで保存する、口頭で引き継ぐ。

**影響:** pushとIssueのリンク更新までが共有手順。handoffには確認済み・未確認・次の一手・再実行禁止事項を残す。実機の現在状態は再開時に再確認する。

## 2026-09-10：管理量を変更の規模と影響に合わせる

**判断:** 小変更は短いIssueとPRを基本にし、handoffは中断・引き継ぎ時、decision logは長期的な判断時に作る。READMEを入口にして共通規則はWORKFLOWへ集約する。

**理由:** 1ファイルの変更から装置・DB・Webを横断する変更まである。全件に同じ文書量を課すと運用が続かない。

**代替案:** 全件に設計書・日報・handoffを要求する、入口と規則を多数の文書へ分散する。

**影響:** START_HEREとDEVELOPMENT_RULESは初期段階では作らない。1ファイルでも実機やDBに影響すれば検証を厚くする。

## 2026-09-10：実行設定と開発管理用YAMLを分ける

**判断:** ZOOが読む`beamline.ini`は既存方式を維持する。環境の役割・検証可能範囲・運用上の注意は、後続段階でGit管理する`config/environments.yaml`へ整理する。clone固有情報は必要に応じGit管理外の`config/local.yaml`へ分ける。

**理由:** ビームラインの実行設定と、開発・再開を支援する環境情報は目的が異なる。管理用YAMLは開始時の案内とhandoffの環境識別に役立つ。

**代替案:** `beamline.ini`をYAMLに置換する、管理用YAMLを設けず情報を散在させる、両方に同じ装置設定を書く。

**影響:** 今回は仕様の文書化まで。実行設定や起動処理を変更せず、`beamline.ini.example`も今回追加しない。YAML導入時は文書の環境表との二重管理を解消する。

## 2026-09-10：ZOO開発に使うAIモデルを作業規模で選ぶ

**判断:** 通常の調査、小〜中規模のコード修正、テスト追加、文書化、PR準備は`gpt-5.6-sol`を標準にする。複数モジュールの変更、develop/main統合、装置挙動に関わる判断、設計整理は`gpt-6-astra`を優先する。単純な検索・一覧作成は軽量モデルでもよい。

**理由:** ZOOのアルゴリズム自体が常に高度というより、古いPythonコード、BL32XU・BL45XU・BL41XUの差、設定・装置・DB・Webの関係、実機影響の判断が難しい。通常作業には速度と能力のバランスを取り、大きな判断にはより強いモデルを使う。

**運用上の制約:** モデルの判断だけで実機操作や本番DB更新を行わない。対象環境、実施した検証、未確認事項を記録する。BL32XUでの確認をBL45XU・BL41XUの合格とは扱わない。モデル選択は作業品質を補助するもので、Issue・branch・PR・handoffの正本を置き換えない。

上記の根拠は開発管理整備に関する依頼・合意。対応Issue/PRは文書作成時点で未設定であり、番号を仮定していない。

## 2026-09-14：`beamline.ini`読み込み処理を共通loaderへ段階的に集約する

**判断:** `ZOOCONFIGPATH`から`beamline.ini`を決定し、
`ConfigParser(interpolation=ExtendedInterpolation())`で読み込む機械的処理を、
独立した共通loaderへ段階的に集約する。Phase 1ではloaderと単体テストだけを
追加し、既存production moduleの移行は後続checkpointとする。

**背景:** 現在は複数moduleが`ZOOCONFIGPATH`と`beamline.ini`を個別に扱っている。
一方、設定形式、section/key、初期化順序、各classのconfig属性は既存runtimeの
一部であり、今回の目的は設定アクセス方法の共通化に限定する。

**理由:** 一度にconfig object共有まで行うと、constructor、initialization order、
hidden coupling、循環importの影響範囲が大きくなる。そのためPhase 1ではloader
のみを共通化し、singleton、global object、dependency injection、INI schema変更、
hardware/measurement logic変更を行わない。

**代替案:** 各moduleの個別読込を維持する、最初から全moduleへconfig objectを注入
する、またはglobal singletonへ置換する。前二者は重複を残し、後二者は初期化順序
と隠れた共有状態の変更が大きいため、Phase 1の範囲には採用しない。

**影響:** `ZOOCONFIGPATH`、`beamline.ini`、`ExtendedInterpolation`、既存例外挙動は
維持する。loader導入だけでは通常測定経路は変更されず、production module移行時に
個別の互換性検証が必要になる。関連Issue/PRは未設定であり、番号を仮定しない。

## 2026-09-14：Issueを任意の管理手段とし、branchとhandoverを再開の基盤とする

**判断:** Issueはbug、future task、idea、未着手課題、複数人で共有する課題に利用する
任意の管理手段とする。Issueがなくても、current branch、branch-specific handover、
Git commits、関連architecture/decision文書から作業を開始・中断・再開できるようにする。

**理由:** 実作業のcheckpointはbranchとGit commitに存在し、AI・人間間の再開に必要な
事実と次の一手はhandoverに記録できる。Issueを必須にすると、Issue未作成の小規模作業や
オフライン作業の開始・再開を不必要に妨げる。

**影響:** START/STOP/FINISHはIssueの有無に依存しない。Issueがある場合は課題の共有と
受入条件に利用するが、進捗の正本をIssueへ二重記録しない。

## 2026-09-14：runtime、live config、thin launcherの責任を分離する

**判断:** `yamtbx.python`をDIALS/cctbx/yamtbx環境を提供する標準runtime/dispatcherとし、
`ZOOCONFIGPATH`と`beamline.ini`をZOO runtime configurationとして扱う。将来の
beamline-specific launcherは主に`ZOOCONFIGPATH`を選択して`yamtbx.python`を呼ぶ薄い層とする。
live `beamline.ini`はGit pull/mergeで自動変更せず、Git側のbeamline別canonical configと
明示的な適用操作を分離する。

**理由:** Python runtime、ZOO import path、beamline設定、live適用操作を一つのlauncherや
Git操作へ結合すると、実行環境と装置設定の変更範囲が不明確になるため。

**影響:** 歴史的な`zoo.python`は直ちに削除・変更しない。canonical/live比較、beamline
identity確認、backup、explicit applyは将来の検討事項であり、今回はscriptを追加しない。

## 2026-09-14：Phase 1 production migrationを小さなcheckpointに分割する

**判断:** `ZooConfig`の正式test確認後、Phase 1のproduction migrationは一度に全moduleへ
適用せず、まず`Libs/BLFactory.py`の設定path構築・parser読込だけをloaderへ委譲する。
`BSSconfig.py`、`Device.py`、`Zoo.py`、`ZooNavigator.py`、`lets_goto_zoo.py`は別checkpoint
で評価する。

**理由:** `BLFactory`は設定読込後に既存のconfig属性、key取得、BSSconfig生成、hardware初期化
へ進むため、loader委譲だけを独立に検証できる。複数moduleを同時変更すると、constructorや
initialization orderの差異を切り分けにくくなる。

**影響:** 今回の移行ではconfig object共有、singleton化、constructor変更、initialization
order変更、hardware/device/measurement logic変更を行わない。既存のpath表示と`BLFactory.config`
属性は維持し、offline testでloader接続と代表的な設定値を確認する。

## 2026-09-14：Phase 1 migrationの完了境界とCoaxImageのPhase 2扱い

**判断:** Phase 1の対象moduleについて、`ZooConfig.load_config()`へのloader委譲と
offline回帰確認を完了した。`Libs/CoaxImage.py`はPhase 1から除外し、Phase 2の明示的課題
として残す。Phase 1の状態は「implementation complete / offline verified」とするが、
実機によるhardware verificationは未実施でありpendingとする。

**根拠:** CoaxImageのconstructorは`self.blf.config`を`self.config`として再利用し、同じ
parserへ`beamline.ini`を読み込む（`Libs/CoaxImage.py:50-54`）。単純なloader置換は
config object identity、constructor relationship、hidden couplingを変更する可能性があり、
Phase 1の責任範囲を越える。残存するstandalone utility、launcher variant、legacy/dead
example、test/fixtureの直接読み込みも、通常測定coreの安全なloader移行対象とは扱わない。

**検証:** 移行module・A分類・B分類constructor baseline・CoaxImage baselineを含むfocused
offline suiteは`42 passed`。Phase 1開始直前のbase commit
`1996d2c4aca0ac5f2cf4272320d105869c740fa5`を別worktreeへ展開し、同じruntime・同じ
書込み可能cwdで比較した結果、baseは`64 passed, 17 failed`、currentは`106 passed,
17 failed`だった。17件はtest名・失敗箇所・例外が一致した。repo直下のread-only cwdでの
current実行では`105 passed, 18 failed`となり、追加1件は`useresa.log`作成失敗である。
したがってPhase 1由来の新規regressionは0件であり、残る17件とlogging条件はUserESAの
既存test/fixture・実行環境課題として別途扱う。

**影響:** CoaxImageのconfig object identityを維持したままPhase 2で扱いを決めるまで、
production codeは変更しない。full-suite failureの原因整理とhardware verificationは
別の確認事項として残す。関連Issue/PRは未設定であり、番号を仮定しない。

## 2026-09-14：Phase 1 closure preparationの境界

**判断:** Phase 1のproduction migrationは現在のmigrated scopeで閉じ、これ以上の
production code変更は行わない。focused offline suiteは`42 passed`、base/current比較で
Phase 1由来の新規regressionは0件である。hardware verificationは未実施として別工程に
残す。UserESAの既存test failureはPhase 1とは独立したtechnical debtとして記録する。

**影響:** closureではmodule/test対応表、base/current evidence、低リスク順のhardware
verification plan、rollbackとcommit traceabilityだけを文書化する。実機接続やcommand送信、
CoaxImage移行、Phase 2のconfig object共有は行わない。main/developへのmergeは行わない。

## 2026-09-15：zoo-hub work-item systemを現在の作業状態索引とする

**判断:** ZOOおよび関連repositoryをまたぐ独立作業は、zoo-hubの
`docs/work-items/registry.md`で一覧化し、各work-item fileを作業identity、scope、受入条件、
tests、repository、branch、base、HEAD、完了・未完了事項、exact next actionの記録とする。
Issueはoptionalであり、conversationやAI sessionは正本ではない。

ZOO内では、work-itemが横断的な現在作業の索引・状態を持ち、branch-specific handoverは
repository固有のcheckpoint事実・未確認事項・再実行上の注意を補足する。両者と実際のGit状態を
再開時に照合する。

**理由:** 旧来のIssue中心運用や単一handoverだけでは、複数workを独立に中断・再開する際の
repository、branch、HEAD、次の一手を一意に探せない。zoo-hubのwork-itemを正本にすることで、
古いIssue/handover記録を削除せずに、現在の読者が採用すべき運用を明確にする。

**影響:** 既存のIssue中心の記述はhistorical decisionとして残す。新しい作業は、可能な限り
zoo-hubでwork-itemを作成してから開始する。既存handoverは削除せず、work-itemから参照する。

## 2026-12-17　ZOO-012 標準線量表に硫黄と平均溶媒率を反映する

`Libs/en_dose.csv` を、試料組成が未知の場合に使う標準モデルで計算する。
`KUMA.py` は `[files] dose_csv` が指す表を3次補間する。係数の単位は MGy/(photons/µm²)。
目標線量をこの係数で割ると許容光子密度になる。実際の参照先は配備先ごとに確認する。

### 標準モデルと適用範囲

- 旧表はリゾチームの入力から硫黄を省いた条件で全88点が再現された。硫黄を単量体あたり10個とする。単位格子では8分子で80個。
- `Libs/Raddose.py` の `sample="lys"` は個別のリゾチームモデルで溶媒率38%を維持する。
  標準表には `sample="zoo"` を使い、[Wlodawer らが報告したタンパク質結晶の平均溶媒率51%](https://febs.onlinelibrary.wiley.com/doi/10.1111/j.1742-4658.2007.06178.x) を採用する。
  S の含有率と NaCl 1.5 M は従来のリゾチームを想定した条件で、母集団の平均値を使うのは溶媒率のみ。
- 標準モデルは仮想格子。タンパク質部分の体積を保つため、a、b は各78 Å、角度は各90°のまま、
  c を 36 × (1 − 0.38) / (1 − 0.51) = 45.551020 Å とする。
  実測したリゾチーム結晶の格子定数とは区別する。

1 Å、目標10 MGyで許容光子密度は旧表の約2.34×10¹⁰から約1.83×10¹⁰ photons/µm²に下がる。
試料の推定吸収線量は、この光子密度と試料固有の線量係数の積になる。
たとえば300残基、S 11個、溶媒率51%で NaCl 1.5 M なら約9.46 MGy、3 M なら約11.93 MGyとなる。
高塩濃度、高溶媒率、金属や Se 等を含む試料、特に吸収端付近では組成とエネルギーを個別に評価する。
標準表は全試料で目標線量以下になることを保証しない。

### RADDOSE 2 による再現

[旧版の入力形式](https://raddo.se/legacy/) を使う。検証した Linux x86-64 版の SHA-256 は
`b6201bd9048e988c9dd1f49500c628fe2eba76580f5858b05eedfcf872ae72a2`。
実行ファイル、依存ライブラリ、第三者のソースは収録しない。
1 µm 角の一様ビームで 1 photon/s を1秒間照射する。1画像の線量を Gy から MGy に変換すると、
1 photon/µm² あたりの係数になる。結晶寸法とビーム寸法の入力単位は mm、Na と Cl の濃度は各1500 mmol/L。

```text
ENERGY 12.39840
CELL 78 78 45.551020 90 90 90
NRES 129
NMON 8
PATM S 10
SOLVENT 0.51
CRYST 0.5 0.5 0.05
BEAM 0.0010 0.0010
PHOSEC 1.0e+00
EXPO 1.00
IMAGE 1
SATM Na 1500.0 CL 1500.0
```

上の1 Åでの直接計算は 5.47×10⁻¹⁰。表は 6.0〜49.5 keV を 0.5 keV 刻みで作り、1 Åでの補間値は約5.465×10⁻¹⁰となる。
次の例では、実行できる RADDOSE 2 の絶対パスを環境変数 `RADDOSE2` に設定してから、計算用端末のリポジトリ直下で実行する。
一時ディレクトリ内の入力だけを使用し、既存の表、共有ログ、装置設定には書き込まない。

```bash
out=$(mktemp)
python3 - > "$out" <<'PY'
import csv, io, os, re, subprocess, sys, tempfile
from pathlib import Path
from Libs.Raddose import Raddose

data = io.StringIO(newline="")
writer = csv.writer(data)
writer.writerow(["energy", "dose_mgy_per_photon_density"])
with tempfile.TemporaryDirectory() as tmp:
    rad = Raddose()
    rad.common_dir = tmp
    rad.sample = "zoo"
    rad.setBeamsize(1.0, 1.0)
    rad.setPhosec(1.0)
    rad.setExpTime(1.0)
    rad.setSalCon(1500.0)
    for i in range(88):
        rad.energy = 6 + i / 2
        rad.writeCom()
        lines = Path(rad.comfile).read_text().splitlines()
        inp = "\n".join(lines[2:lines.index("EOF")]) + "\n"
        log = subprocess.check_output(
            [os.environ["RADDOSE2"]], input=inp.encode(), timeout=10
        ).decode("latin-1")
        m = re.search(r"Absorbed dose per image \(Gy\)\s+(\S+)", log)
        if "RADDOSE - version 2" not in log or "Unknown keyword" in log or not m:
            raise ValueError(rad.energy)
        writer.writerow([f"{rad.energy:g}", f"{float(m[1]) / 1e6:.2E}"])
sys.stdout.buffer.write(data.getvalue().encode("ascii"))
PY
cmp "$out" Libs/en_dose.csv
```

オフラインの回帰試験は `python -B -m pytest -q -p no:cacheprovider tests/test_kuma_dose.py`。
切り戻す場合は変更前の `543d641` の表と入力を一緒に復元して参照先を確認し、未実行分の条件を再計算する。
計算済みの測定条件や既に照射した線量は表の変更で戻らない。
