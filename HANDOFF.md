# Claude Code への引き継ぎメモ — 打鍵カウンター

## これは何
WindowsでPC全体のキー入力「回数」だけを数え、システムトレイに常駐するツール。
キーの内容（何を打ったか）は記録しない。回数だけをカウント・保存する。

## 構成ファイル
- keycounter.py        … 本体（pynputで打鍵を監視、pystrayでトレイ常駐、tkinterで最前面ウィジェット表示）
- start_keycounter.vbs … pythonwで窓なし起動するランチャー
- install_autostart.bat… スタートアップ登録（PC起動時に自動常駐）
- README.md            … 利用者向け手順
- keycount_data.json   … 日別カウント（自動生成）
- keycounter_config.json … ウィジェットの位置・表示ON/OFF＋計測対象（running_targets）（自動生成）
- claude_time_data.json … 日別のClaude Code起動秒数（自動生成。打鍵数とは別ファイル）

## 動作確認状況
- Linuxサンドボックスでは実行不可（pynputがX/画面を要求、本来Windows用のため）。
- 構文チェック(py_compile)は通過済み。
- カウント/JSON保存/再読み込みのロジックは単体テストで動作確認済み。

## Windows実機でやってほしいこと
1. `pip install pynput pystray pillow`
2. `python keycounter.py` で起動し、トレイに「A」アイコンが出るか、
   キーを打つとアイコンのツールチップ「今日/累計」が増えるかを確認。
3. 問題なければ start_keycounter.vbs（窓なし起動）と
   install_autostart.bat（自動起動登録）の動作を確認。

## 想定される詰まりどころ
- pythonw のパスが通っていない場合、start_keycounter.vbs の "pythonw" を絶対パスに。
- ウイルス対策ソフトがキー監視をブロックする場合あり（許可が必要）。
- pystray のトレイ実装はバックエンド依存。Windowsなら win32 バックエンドで動く想定。

## 現状（2026-06-12 更新・Windows 11 実機で検証済み）
- Python 3.14.5 / pythonw あり（PATH通過 → `C:\Users\oshiro.shione\AppData\Local\Programs\Python\Python314\pythonw.exe`）。pynput・pystray・pillow すべて導入済み。
- keycounter.py は py_compile OK。本体は実機で `pythonw keycounter.py`（PID 確認済み）として常駐し、keycount_data.json にカウント実績あり。コア機能は実機検証済み。
- 上記より「Linuxサンドボックスで実行不可／Windows未検証」という上の記述は過去の状況。

### 自動起動の不具合を修正（重要・2026-06-12）
- **見つかった不具合**: 旧 install_autostart.bat は start_keycounter.vbs だけを Startup フォルダにコピーしていた。ところが VBS は「自分と同じフォルダの keycounter.py」を探す作り（`scriptDir & "\keycounter.py"`）。Startup には keycounter.py が無いため、ログイン時に `(Startup)\keycounter.py` を探して見つからず、pythonw（窓なし）ゆえエラーも出ないまま**自動起動が黙って失敗していた**（手動ダブルクリック起動だけが動いていた）。
- **修正**: install_autostart.bat を、keycounter.py への**絶対パスを埋め込んだ小さな ASCII ランチャー**を Startup に生成する方式へ変更。keycounter.py 本体・データはこの dev フォルダに置いたままで、Startup には ASCII の launcher だけを置く。
- **検証済み**: 生成されたランチャー（`pythonw "<絶対パス>\keycounter.py"` を窓なし起動）が wscript 経由で実際に pythonw を起動することをプローブで確認。Startup への登録も実施済み（次回サインインから自動起動が機能する）。pythonw は PATH 解決済み。
- 旧登録（VBSだけコピーした 629B 版）は差し替え時にバックアップを取り、不要になったため削除済み（dev フォルダは成果物のみのクリーンな構成）。

### 常時表示ウィジェットを追加（2026-06-12）
- tkinter（標準ライブラリ＝**追加 pip 依存なし**）で、デスクトップ最前面に「今日／累計」を常時表示する小窓を実装。フレームレス・タスクバー非表示・半透明・ドラッグ移動・位置とON/OFF記憶（`keycounter_config.json`）。トレイメニューと右クリックで表示切替。
- **スレッド設計（重要）**: tkinter の mainloop は必ず**メインスレッド**。pystray のトレイは**別スレッド**（`threading.Thread(target=icon.run)`）。pynput リスナー／自動保存も各スレッド。トレイ側コールバックは tk を直接呼ばず `widget_visible`/`_stop` フラグを立てるだけで、tk 側の `_tick`（after で250ms毎）が反映する。これで「tk は生成スレッド以外から触らない」を守りデッドロック/クラッシュを回避している。崩さないこと。
- 検証: py_compile OK。一時フォルダ（実データ非汚染）で実起動し、可視ウィンドウ `TkTopLevel` 生成・例外なし・3スレッド共存を確認済み。

### Claude Code 起動時間カウントを追加（2026-06-12）
- 目的: 「Claude Code もしくは CLI を使っている時間を数えたい」「**前面じゃなくても、動いていたら記録したい**」という要望に対応。
  AskUserQuestion で計測対象を確認し「**Claude Code 起動中の時間**（前面・無操作を問わず、プロセスが生きている間）」を採用。
  ※当初は「前面が端末/VS Code＋操作中」の方式で実装したが、ユーザー要望でプロセス起動ベースへ作り替えた（前面/無操作の判定は撤去）。
- 仕組み（**追加 pip 依存なし**・標準 `ctypes` のみ）: 専用デーモンスレッド `tracker_loop` が `TRACK_INTERVAL`（既定2秒）毎に、
  `CreateToolhelp32Snapshot`+`Process32FirstW/NextW` で全プロセスの (pid, 実行ファイル名) を取得し、`running_targets` のいずれかに該当する
  プロセスが起動していれば今日の秒数に TRACK_INTERVAL を加算する（前面ウィンドウや無操作は一切見ない）。
  該当判定は `name`（小文字 basename 一致）＋任意の `path_contains`（フルパス部分一致。必要時のみ `OpenProcess`+`QueryFullProcessImageNameW` でパス取得）。
  ハンドル/ULONG_PTR は 64bit で切れないよう ctypes の restype/argtypes・`c_size_t` を明示。INVALID_HANDLE_VALUE は `c_void_p(-1).value` で判定。
- **claude.exe の同名問題（重要）**: Claude Code CLI は `...\npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe`、
  Claude デスクトップアプリは `...\WindowsApps\Claude_...\app\Claude.exe`。**どちらも basename は claude.exe**。
  そこで既定 `running_targets = [{"name":"claude.exe","path_contains":"claude-code"}]` とし、パスに `claude-code` を含むCLIだけを対象にしてデスクトップアプリを除外する。
  実機検証時、claude.exe 17個のうち CLI=6・デスクトップアプリ(WindowsApps)=11 を正しく分離できた。
- データ: 秒数は `claude_time_data.json`（日付→秒）に保存。打鍵数 `keycount_data.json` とは**別ファイル**にして `sum(data.values())`（累計打鍵）を汚さない。
  `saver_loop` が `time_dirty` 時に保存、`quit` でも保存。`reset_today` は打鍵とClaude時間の両方の「今日」を0にする。
- 表示: ウィジェットに3行目「Claude」（今日の起動時間, 例 `1h05m`）を追加。トレイメニューにも「Claude起動 今日: …」を追加。
- スレッド設計は不変（tk=メイン／tray・saver・tracker=別スレッド、tk は `_tick` 経由でのみ更新）。**この設計は崩していない**。
- **挙動の注意**: プロセス起動ベースなので、Claude Code を**起動したまま放置した時間も加算される**（裏で作業させた時間を数えられる利点の裏返し）。
  「無操作がN分続いたら一時停止」が必要なら後から追加可（GetLastInputInfo を使う旧実装が出発点）。
- 設定: `keycounter_config.json` の `running_targets`（dictのリスト）で対象を変更可。`null`/無効なら既定を使用。複数指定可。
- 検証済み: py_compile OK。実機で `is_target_running(default)`＝True（CLI検出）・デスクトップアプリ除外を確認。
  一時フォルダ（実データ非汚染）で `tracker_loop` を回し「起動中は加算／終了で停止／再起動で再開／保存・再読込／打鍵合計は無影響」を確認。エンコードは UTF-8・BOMなし・strict 妥当。
- **実機反映には稼働中インスタンス（旧コード）の再起動が必要**（データはjson保存済みなので再起動で引継ぎ）。

### ウィジェットを横並び統合レイアウトに変更（2026-06-12）
- 要望: 「キーカウントが出る横に Claude（CLI）起動時間ものせて。統合して」。AskUserQuestion（プレビュー付き）で「横2列・今日/累計そろえ」を選択。
- 変更: ウィジェットを縦3行（今日/累計/Claude）から **4列2行** に再構成。左ブロック＝キー打鍵（今日/累計）、右ブロック＝Claude起動時間（今日/累計）。
  grid 列: c0=キー見出し / c1=キー数値(右寄せ minsize72) / c2=Claude見出し(左に padx 24 の余白) / c3=Claude時間(右寄せ minsize72)。行0=今日, 行1=累計。
  ```
  今日   1,234     Claude今日  1h05m
  累計  35,811     Claude累計  3h05m
  ```
- コード: `lbl_run`→`lbl_run_today`/`lbl_run_total` の2ラベル。`_run_seconds_today()`→`_run_seconds()`(今日, 累計sum を返す)。
  `_tick` で両ラベル更新、`_run_time_text`(トレイ)も「今日:… / 累計:…」に。Claude累計は `sum(run_secs.values())`。
- 検証済み: py_compile OK。一時フォルダで `_build_widget` 実生成（約312×72・例外なし）し、ラベルが 今日1,234 / 累計35,811 / Claude今日1h05m / Claude累計3h05m と正しく反映されることを確認。UTF-8 BOMなし strict 妥当。**実機反映には稼働中インスタンスの再起動が必要**。

#### トレイのツールチップにもClaude時間を統合（2026-06-12）
- 要望「トレイアイコンにマウスを乗せたとき一緒に表示して」。`_title_text()` を追加し、ツールチップを2行に：`打鍵 今日:… / 累計:…` ＋ `Claude 今日:… / 累計:…`（計~51字、szTip 128字制限内）。
- 打鍵時(`on_press`)だけでなく `saver_loop`（5秒毎）と起動直後(`__init__`末)でも `icon.title` を更新するので、**打鍵が無くてもClaude時間が増える**。実機で再起動し可視窓を確認済み。

#### ウィジェットをコンパクト化（2026-06-12）
- 要望「デスクトップをもっとコンパクトに・邪魔にならないように」。半透明を 0.92→**0.80**、フォント縮小（cap 10→8 / num 14→10）、frame padding 12/8→7/2、各行を「ラベル 打鍵数 / Claude時間」の1行にまとめ（"Claude今日/累計"の長い見出しを廃し、色=青打鍵/緑時間で区別。区切りは"/"）。
- サイズ実測 **312×72 → 160×46**。実機で再起動し右上に 160×46 の可視窓を確認済み。py_compile OK・UTF-8 BOMなし strict。

#### さらに「今日/累計」ラベル削除＋"/"後ろを詰める（2026-06-12）
- 要望「今日 累計という文字を削除して、/ の後ろのバッファも詰めて」。行ラベル(今日/累計)を撤去し各行を `打鍵数 / Claude時間` のみに。列を 0=打鍵数(右寄せ minsize48 で"/"位置そろえ) / 1="/"(padx=(3,1)) / 2=Claude時間(左寄せ sticky=w・minsizeなし＝"/"に密着)。cap_font も削除。
- どの行が今日/累計かは上=今日・下=累計で、フルラベルはトレイのツールチップ側に残る。サイズ実測 160×46 → **約106〜120×46**。実機で再起動し右上に 106×46 を確認済み。

### コピペ/ショートカットを数えない仕様を追加（2026-06-12）
- 要望: 「文字数カウンターでは、コピペでは文字数が増えないようにして」。
- 前提（説明済み）: 本ツールは pynput で**物理キー押下**を数える。貼り付け（Ctrl+V）しても**貼り付けた文字はキーイベントを出さない**ので、元々「貼り付けた文字数ぶん」は増えていない。増えていたのは Ctrl+V の2打だけ。
- 実装: `on_release` を追加して**現在押下中の修飾キー集合 `self._held`** を維持（リスナースレッドのみが触るのでロック不要）。`on_press` で次を**数えない**：
  (1) 修飾キー自体（Ctrl/Alt/Win/Shift/CapsLock = `MODIFIER_KEYS`）、
  (2) `CMD_MODIFIERS`(Ctrl/Alt/Win) を押しながらのキー＝ショートカット（コピー/カット/貼り付け含む）、
  (3) `Shift+Insert`（貼り付け。Ctrl+Insert は Ctrl 判定で除外済み）。
  Shift+文字（大文字）は文字として数える（Shift 自体は数えない）。リスナーは `on_press` と `on_release` の両方を登録。
- 修飾キー集合は `_keys(*names)` で `getattr(keyboard.Key, ...)` から環境依存メンバーを安全に構築（無いメンバーは無視）。`INSERT_KEY` も同様。
- 注意: AltGr で特殊文字を打つ配列（欧州系）では Alt 併用も除外されるため、その文字は数えない。JP配列では通常問題なし。必要なら `CMD_MODIFIERS` から alt 系を外す。
- 検証済み: py_compile OK。実 pynput の Key/KeyCode で「通常入力=加算／Ctrl+V・コピー・カット=0／Shift+大文字=1／Shift+Insert=0／修飾キー単体=0／併用後も復帰し `_held` が空に戻る」を確認。UTF-8・BOMなし・strict 妥当。
- **実機反映には稼働中インスタンス（旧コード）の再起動が必要**。

#### トレイアイコンのクリックで表示/非表示トグル（2026-06-12）
- 要望「いつでも表示/非表示できるように、ボタンをシステムトレイに置いて」。既に右クリックメニューに「ウィジェットを表示」(checked=widget_visible)があったが、より手軽にするため当該 `MenuItem` に **`default=True`** を付与＝トレイアイコンのクリック（Windows backend では概ね左クリック/ダブルクリック）で `toggle_widget` が発火しトグルする。右クリックメニュー項目もそのまま残す。状態は `keycounter_config.json` の visible に保存。
- 検証: py_compile OK。構築したメニューの default フラグが該当項目だけ True、`toggle_widget` で widget_visible が True↔False と反転し cfg.visible も同期することを確認。実機で再起動済み。

### ファイルのエンコード（重要・崩さないこと）
- keycounter.py … UTF-8（BOMなし）。Python 既定。
- install_autostart.bat … **純 ASCII**。chcp も自己再起動も使わない（どのコンソール・コードページでも確実に動き、文字化けの原因を構造的に排除）。メッセージは英語。日本語を足すと再びコードページ依存になるので**入れないこと**。
- Startup に生成される start_keycounter.vbs（launcher）… **純 ASCII・BOMなし**。日本語を書かない（ASCII なら UTF-8/CP932 どちらで読まれても同一）。絶対パスを埋め込むので Startup 側に keycounter.py は不要。
- dev フォルダの start_keycounter.vbs（手動ダブルクリック用）… CP932（Shift-JIS）。日本語はコメントのみで実行行は ASCII。keycounter.py と同じフォルダにあるので相対参照でも正しく起動する。安易に UTF-8 変換しないこと（wscript は日本語環境の既定 ANSI=CP932 で読むため）。
- keycount_data.json / keycounter_config.json … UTF-8（自動生成の JSON）。手で触る必要は基本なし。
