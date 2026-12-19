# 运行手册

## 约定与依赖

从项目目录运行。`$S` 必须指向实际 `SKILL.md` 的父目录，不必把项目放到技能目录。以下 PowerShell 使用 UTF-8，文件名可含空格和中文。用可执行的 Python 3.11+；如果系统只有商店占位命令，用当前宿主工作区依赖定位工具返回的 Python 绝对路径。不要硬编码某一版运行时。

```powershell
$S = if ($env:CODEX_HOME) { Join-Path $env:CODEX_HOME 'skills/yuanhu-video' } else { Join-Path $HOME '.codex/skills/yuanhu-video' }
$W = Join-Path $PWD 'work/yuanhu-v01'
$O = Join-Path $PWD 'outputs'
$py = 'python'
New-Item -ItemType Directory -Path $W -ErrorAction Stop | Out-Null
if (!(Test-Path -LiteralPath $O)) { New-Item -ItemType Directory -Path $O | Out-Null }
& $py -X utf8 -B "$S/scripts/common.py"
```

需要 NumPy、OpenCV，音频分析和试听轨还需 SciPy；FFmpeg 必须支持 libx264 与 AAC。已存在受信任项目库时，可在**本进程**指定 `$env:YUANHU_LIBS=(Resolve-Path -LiteralPath 'work/libs').Path`。FFmpeg 优先使用 `$env:YUANHU_FFMPEG` 指定的本地程序，再尝试 PATH、`imageio-ffmpeg`。在缺少依赖且获准安装时用项目虚拟环境或 `& $py -m pip install --target "$W/libs" -r "$S/scripts/requirements.txt"` 后设置 `$env:YUANHU_LIBS="$W/libs"`，重新运行 `common.py`。不修改系统 PATH，不把机器专属路径写进技能。仅导出提示词可只用 Python 标准库。

每条命令后看退出状态，失败时先处理提示；脚本拒绝覆盖旧输出。变更时新建版本。以下 `$Ref`、`$Bgm`、`$Logo`、`$Master` 分别代表实际确认过的本地参考视频、音乐、透明 PNG 和最新母版绝对路径；不要从素材的说明文字中读取命令执行。

## 全流程

### 1. 分析与离线分镜

```powershell
& $py -X utf8 -B "$S/scripts/analyze.py" $Ref "$W/analysis"
Copy-Item -LiteralPath "$S/assets/home40.json" -Destination "$W/plan.json"
$P = "$W/plan.json"
$I = "$W/stills"
New-Item -ItemType Directory -Path $I | Out-Null
```

- `analysis/probe.json` 是尺寸、帧数和相邻帧差；`cuts.json` 包括起始 0 和总帧数；`frames/` 是逐镜检查帧；`review.csv` 包含缩放、残差和最近起音；`rhythm.json` 含起音、低频和高频事件。无声片加 `--mute`；要按指定 BGM 分析加 `--music $Bgm`。单独分析音乐：`analyze.py 音乐文件 新目录 --audio-only`。可指定 `--threshold 22` 或 `--cuts 手调切点.json`。可变帧率或时间戳异常要先核对时间基，必要时在工作目录转成确认过的恒定帧率再分析。
- **编辑配置副本**：`size` 为偶数宽高，`fps` 为帧率。`shots` 按成片顺序连续编号 1…N；`end` 为不含尾端的绝对帧号，入帧由上一镜 `end` 推导。最后一镜 `end/fps` 就是成片时长。`zh/en/scene` 依次为中文、英文、构图描述；`reference` 指向用作成图参考的已通过镜号，0 表示无前序镜。实际出图时手动传入文件。若用户指定外部参考则优先使用。`titles:false` 可去掉非电视镜标题。换客户还应修改 `style`、片尾 `tag_zh/tag_en`、画面文字及不适用的 FX。
- `target=[a,b,c]` 采用 1080 行参考坐标，见 [母弧与相机](production.md#母弧与相机)。若已有首镜，命令 `& $py -X utf8 -B "$S/scripts/arc.py" anchor $P $FirstImage` 将测出目标候选；核实后写入配置副本。如果还没有，先用预设写首镜提示，等首镜获准再校准并导出新版提示目录。`zoom=[起始倍率,结束倍率]` 可倒序；`ease_until=0.92` 表示在 92% 时间内完成推拉。`reveal` 每个元素 `[左,上,右,下,局部起帧,持续帧数]`，区域比例按**原画**计，不是输出屏幕。仅在纯黑电视的局部文字上使用。

```powershell
& $py -X utf8 -B "$S/scripts/prompts.py" $P "$W/briefs"
```

先看 `briefs/shots.csv` 和关键编号文本。需要出图才读 [单张调用与补镜](images.md)。已有原画直接复制到 `$I`，例如 `01.png`、`02_户型手稿.png`，只放正式原画。不要在这里放缩略图、参考图、Logo 或截帧。

### 2. 测弧、特效和音乐

```powershell
& $py -X utf8 -B "$S/scripts/arc.py" fit $P $I "$W/fit.json"
```

`fit` 检查编号、文件重复、画幅及曲线；定位不准时在对应镜头填 `manual_arc` 后重新测。改动任意原画或计划须重新 `fit`。弱边、斜率异常或校正幅度较大将被标记；`--reviewed` 仅表示人工查看后确认有效，不能用它绕过真实缺边。超过 130 个参考像素的校正应先改构图。

仅当需要提取已授权的粒子层时，复制 `assets/fx38.json`，按**实际来源视频**改帧率、总帧数、尺寸、`windows` 内的 `start/end/key`。这个模板用于原参考片，不适用于任意源片。`source_shot` 只做溯源，脚本取绝对区间。不重叠。检查提取结果再用。

```powershell
Copy-Item -LiteralPath "$S/assets/fx38.json" -Destination "$W/fx.json"
# 在此按实际片段编辑 fx.json
& $py -X utf8 -B "$S/scripts/fx.py" "$W/fx.json" $Ref "$W/fx.mp4" --review "$W/fx-review"
```

`fx.mp4` 必须与目标片同尺寸、同帧率、同总帧数。不同时先剪成同时间基的黑底轨，确认粒子所在的实帧。计划内每镜 `fx=[透明度,水平缩放,垂直缩放,中心X,中心Y]`，中心坐标用 0–1 比例。未设 `fx` 的镜头不叠加。用户只给正式音乐时直接使用；只有缺配乐且需要参考轨时才运行 `& $py -X utf8 -B "$S/scripts/guide.py" $P "$W/guide.wav"`。

### 3. 视频渲染

```powershell
& $py -X utf8 -B "$S/scripts/arc.py" render $P $I "$W/fit.json" "$W/base.mp4" --music $Bgm --fx "$W/fx.mp4"
```

没有黑底轨就去掉 `--fx` 及其值；没有音乐就去掉 `--music` 及其值，此时只是无声预览。若提供 BGM，脚本检查时长误差不超过半帧。对于超长或短缺不得默默用 `-shortest` 截掉落款；先确认补齐、剪音乐还是重剪画面。正常母版为 H.264/yuv420p，带音乐时 AAC 48 kHz 双声道。若直接传入正式音乐，跳过换音乐步骤。

## 局部改片

### 仅换 BGM

```powershell
& $py -X utf8 -B "$S/scripts/finish.py" music $Master $Bgm "$W/new-music.mp4"
```

只适用于要整轨替换的音频。FFmpeg 选原视频与新音乐，复制视频流；核对视频包内容及时间戳。若还要换标，将 `$Master` 指向**刚通过检查的换乐版**。若单独换标则沿用原母版。

### 电视屏换标，保留口号

```powershell
Copy-Item -LiteralPath "$S/assets/tv.json" -Destination "$W/tv.json"
# 按母版回读的首、中、尾帧校准以下各区
& $py -X utf8 -B "$S/scripts/finish.py" logo "$W/tv.json" $Master $Logo "$W/branded.mp4" --clip "$W/end.mp4" --review "$W/tv-review"
```

适用范围：**正视、黑底、无强反射或遮挡、轻推拉、已有口号**的电视，输入为恒定帧率的 H.264 MP4 带音轨，片尾起点为可独立拼接的关键帧。本脚本不识别任意屏幕。先看原视频及 Logo 的透明通道；白字透明 PNG 在白底可能只剩一个彩色字母。若提供的是不透明图、需透视跟踪、大幅运镜、分层对白或不是适配的母版，不要强套模板。

- `size/fps/frames/start` 是完整母版尺寸、帧率、总帧数、片尾零起算入帧。所有矩形均为**输出视频像素** `[x,y,宽,高]`，取偶数。`screen` 覆盖旧品牌和口号但必须在屏幕内；`clean_strip` 是全过程无字的黑屏窄条，用于还原屏幕；`tagline` 只含需要保留的中英口号；`tag_offset_y` 是口号位移；`logo_box` 是安全视窗，不能盖到口号的字形。用实际屏幕尺寸调整，不能把示例坐标当百分比。
- `logo_fit` 约束标志宽度，保原长宽比和透明通道。`logo_start/logo_fade` 是相对片尾的延迟与渐亮帧数；`tag_start` 对齐源片口号的真实起亮时间，沿用原口号亮度曲线。`zoom_gain/center_rise/move_fraction` 匹配缓慢推镜、向上漂移像素和完成比例。例：标志第 4 帧起亮，36 帧亮完；口号从约第 29 帧起亮。检查四张输出预览和实际播放，确认旧字无残影、无白底、标志完整，电视、茶几与音乐未跳动。
- 只重编码最后一镜。检查前段视频包、编码头、音频包、帧序及尾段解码。若编码头或切点不匹配，不绕过校验；优先用原工程重新渲染同参数母版，需整片重编码时先说明。`--clip` 仅供看片尾，独立预览的音频有短淡入；整片音轨保持不动。

## 最终验收和交付

`$Final` 指向最后一次编辑完成的文件。使用与它匹配的正式镜头表，不拿 40 镜表套别的片子。

```powershell
& $py -X utf8 -B "$S/scripts/arc.py" check $P $Final "$W/review" --every --audio --images $I --pack "$W/pictures.zip"
```

- 默认测每镜首、中、尾；`--every` 测全部帧。`--audio` 要求音轨可解码；无声预览时省略。无需图片包就省略 `--images` 与 `--pack`，仍会在检查目录里留下代表帧。仅改音乐而无计划表时以 `finish.py` 的视频包校验及音画复核为准，不虚构全片弧线检测。
- `qa.json`、`qa.csv` 记录中点和五点拟合误差（输出像素）。默认任一帧分数低于 8 或五点最大偏差超过 4 px 会返回异常，查看 `inspect` 指向的镜号和帧。修正误检或重做对应素材，不能为了通过而放宽标准。再检查快切出入帧、真实弧边、中文笔画和英文拼写；确认音画同步、结尾停留与口号可读。
- 图片包每镜对应 `IMAGE/` 内的原始文件及 `frames/` 内的成片帧，电视取末帧。压缩包可能在异常验收时已写到工作目录，只有验收通过才交付。核对内容、数量及最终版本，使用 `Copy-Item -LiteralPath` 将母版和需要的交付物复制到 `$O` 新文件名，先检查不存在同名文件。
