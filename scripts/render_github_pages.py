"""Regenerate both self-contained Pages documents using the bundled evidence."""
from html import escape
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cad_safety_mcp.openai_tools import TOOLS

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src/cad_safety_bench/data"

STYLE = '*{box-sizing:border-box}\nhtml{scroll-padding-top:24px}\nbody{margin:0;background:#f7f9fd;color:#475974;font:16px/1.8 "Segoe UI","Microsoft YaHei",sans-serif}\nmain{width:min(1160px,90%);margin:auto}\nnav,nav div,header,.grid,.row,.actions{display:flex;align-items:center;justify-content:space-between;gap:18px}\nnav{height:76px;border-bottom:1px solid #dce3f0;font-size:14px}\nnav div{gap:32px}\na{text-decoration:none;color:inherit}\na:hover{color:#155ae1}\n.brand{display:flex;align-items:center;gap:10px;color:#102144;font:bold 20px Arial;letter-spacing:-.6px}\n.brand svg{width:34px}\n.lang,.actions a,button{background:white;border:1px solid #cfdaeb;border-radius:9px;padding:7px 16px;font-family:inherit;line-height:1.6;cursor:pointer;color:#233e67}\nheader{padding:42px 0 38px}\nheader div{flex:1;min-width:0}\nsmall{font:600 12px/1.6 Consolas,monospace;letter-spacing:.065em;color:#205fd4}\nheader small:before{content:"";display:inline-block;width:25px;border-top:2px solid;vertical-align:middle;margin-right:12px}\nh1,h2,h3,b,strong{color:#102144;line-height:1.35}\nh1{font-size:clamp(38px,4.35vw,62px);letter-spacing:-.04em;margin:16px 0;line-height:1.21}\nem{font-style:normal;color:#185ee8}\nheader p{max-width:27em;font-size:17px;margin:20px 0 28px}\n.actions{justify-content:flex-start;gap:12px}\n.actions a,button{font-size:15px;padding:11px 22px;font-weight:600}\n.actions a:first-child,button{background:#195ee4;color:white;border-color:transparent}\n.actions a:hover,button:hover,.lang:hover{box-shadow:0 4px 16px #235bcc24;border-color:#7aaaff}\n.part{width:49%;display:block}\n.grid,figure,aside{background:white;border:1px solid #dce5f2;border-radius:16px;box-shadow:0 6px 22px #244c9006}\n.grid{padding:26px 0;gap:0;align-items:stretch}\narticle{flex:1;padding:0 2.5%;font-size:14px;overflow-wrap:anywhere}\narticle+article{border-left:1px solid #dce5f2}\nstrong{display:block;font:650 34px/1.3 "Segoe UI",sans-serif;letter-spacing:-1px;margin-bottom:5px}\narticle:first-child strong{color:#165ee3}\nsection{padding:50px 0;border-bottom:1px solid #dae2f0}\nh2{font-size:29px;margin:8px 0 20px}\nh3{margin:14px 0 6px}\n#results{display:grid;grid-template-columns:1fr 1fr;gap:12px 5%;align-items:start}\nfigure{margin:0;padding:24px;grid-column:2;grid-row:1/3}\nfigure svg{width:100%;margin:18px 0 10px;fill:#253957;font:16px "Segoe UI","Microsoft YaHei",sans-serif}\nfigcaption,footer,.notes{font-size:14px}\n.notes{grid-column:1/-1}\n.notes p{margin:6px 0}\nol{display:grid;grid-template-columns:1fr 1fr;gap:8px 36px;padding-left:24px}\npre,code{font:14px/1.75 Consolas,monospace;overflow-wrap:anywhere}\npre{padding:20px 24px;background:#122343;color:#daebff;border-radius:12px;white-space:pre-wrap}\naside{padding:24px 30px;margin-top:32px}\naside h2{font-size:21px;margin:0 0 10px}\nfooter{padding:26px 0;color:#607492}\n@media(max-width:920px){\nnav div{gap:14px}\nheader p{font-size:15px}\n#results{display:block}\nfigure{margin:20px 0}\nmain>.grid{display:grid;grid-template-columns:1fr 1fr;row-gap:20px}\nmain> .grid article{padding:0 8%}\narticle:nth-child(3){border:0}\n}\n@media(max-width:740px){\nnav div a:not(.lang){display:none}\nnav{height:62px}.brand{font-size:17px}.lang{padding:4px 10px}\nheader{display:block;padding:32px 0 8px}\nh1{font-size:clamp(27px,9.6vw,48px)}\n.part{width:100%;max-width:450px;margin:8px auto}\nsection{padding:32px 0}\nfigure{padding:14px}figure svg{font-size:18px}figcaption,article{font-size:12px}\nstrong{font-size:26px}\nsection .grid,ol{display:block}\nsection article{padding:12px 18px;border:0}\nsection .grid{padding:6px 0}\nh2{font-size:24px}\n.row{flex-wrap:wrap;gap:4px;margin-bottom:10px}\n.actions a{padding:10px 15px}\n}\n\nhtml{scroll-padding-top:98px}\nnav{position:sticky;top:0;z-index:3;background:#f7f9fdf5;backdrop-filter:blur(12px)}\nnav:after{content:"";position:absolute;bottom:-1px;height:2px;background:#2465ed;width:var(--progress,0%)}\nnav a[aria-current]{color:#185ee8}\n:focus-visible{outline:3px solid #4085ff;outline-offset:4px}\n.drawing{position:relative;width:49%;flex:none}\n.part{width:100%}\n.drawing button,.mode{font:600 13px/1.5 "Segoe UI","Microsoft YaHei",sans-serif;color:#174fb9;background:#fff;border:1px solid #cadbf5;padding:5px 11px;border-radius:7px}\n.drawing button{position:absolute;top:0;right:0}\n.drawing button:before{content:"◇";margin-right:6px}\n.drawing button[aria-pressed=true]{color:white;background:#195ee4}\n.wire .part [fill^="url(#"]:not(mask rect):not([fill="url(#grid)"]){fill:#f7faff}\n.wire .part [filter]{opacity:0}\n.wire .part ellipse,.wire .part path{stroke:#165ee3}\n.wire .part pattern path{stroke:#acc9ff}\nfigure .row{gap:8px;flex-wrap:wrap}\nfigure .row small{letter-spacing:0}\n.mode{white-space:nowrap}\n#offline pre{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}\n#offline pre button{background:#263b60;color:white;font-size:13px;padding:7px 13px}\n#offline code{min-width:0}\n#cite a{color:#165ee3;text-decoration:underline;text-underline-offset:4px}\n:lang(en) h1{font-size:clamp(38px,4.65vw,66px);line-height:1.09}\n:lang(en) .part text{font-family:Consolas,monospace}\n@media(max-width:920px){.actions a{padding:10px 14px}nav div{gap:12px}}\n@media(max-width:740px){\nhtml{scroll-padding-top:75px}\n.drawing{width:100%;margin:24px auto 0;max-width:450px}\n.drawing button{font-size:11px;padding:3px 7px;top:-6px}\n:lang(en) h1{font-size:clamp(31px,10vw,47px)}\n.actions{gap:8px;flex-wrap:wrap}\n.actions a{font-size:14px;padding:9px 12px}\nfigure svg{font-size:18px}\n#offline pre{padding:16px}\n}\n@media(prefers-reduced-motion:no-preference){\nhtml{scroll-behavior:smooth}\nbutton,a{transition:color .18s,background .18s,box-shadow .18s}\n}\n@media(max-width:365px){\n nav{gap:5px}\n .brand{font-size:15px;gap:6px;white-space:nowrap}\n .brand svg{width:26px}\n .lang{font-size:12px;white-space:nowrap;padding:4px 7px}\n}\n\nbody{background:white;color:#40516b;overflow-x:clip}\nnav{background:#ffffffed;border-color:#d3e1f2;box-shadow:0 0 0 100vmax #ffffffed;clip-path:inset(0 -100vmax -1px)}\nheader{position:relative;isolation:isolate;padding:50px 0 70px}\nheader:before,header:after{content:"";position:absolute;inset:0 calc(50% - 50vw) -76px;z-index:-2;pointer-events:none}\nheader:before{background:radial-gradient(ellipse at 78% 57%,#c4dcff 0,transparent 52%),linear-gradient(114deg,#f9fcff,#e8f2ff 84%,#f6fbff)}\nheader:after{background-image:linear-gradient(#3876ca19 1px,transparent 1px),linear-gradient(90deg,#3876ca19 1px,transparent 1px);background-size:32px 32px;mask-image:linear-gradient(92deg,transparent 10%,#000 78%,#0006);z-index:-1}\nheader small{letter-spacing:.12em}\nheader p{color:#364d6a}\nheader em{color:#115bda}\n.actions a:first-child,button#copy{background:linear-gradient(115deg,#206dfa,#124bc1);box-shadow:0 5px 14px #104fbb29}\n.actions a,button,.lang{border-radius:8px}\nmain>.grid{position:relative;padding:29px 0;box-shadow:0 10px 34px #23498014,0 2px 4px #23498006}\nmain>.grid article{position:relative}\nmain>.grid article:nth-child(2) strong{color:#057658}\nmain>.grid article:first-child strong{color:#1154ce}\nmain>.grid article:nth-child(2) strong:after{content:"✓";font-size:15px;display:inline-grid;place-items:center;vertical-align:middle;margin:-5px 0 0 10px;width:24px;height:24px;border-radius:50%;background:#ddf6ed}\n.part>rect{display:none}\n.drawing button{background:#ffffffb8;border-color:#b1cbef}\n.part>g:last-of-type text{font-weight:600;fill:#194b96}\nsection{padding:58px 0}\nsection small{letter-spacing:.09em}\n#stress,#cite{background:#f2f7ff;box-shadow:0 0 0 100vmax #f2f7ff;clip-path:inset(0 -100vmax)}\n#stress article small{letter-spacing:0}\n#stress article:nth-child(-n+2) small{color:#047357}\n#stress article:last-child small{color:#934b0a}\n#stress h3{font-size:21px}\nfigure{box-shadow:0 8px 30px #2549820d}\nfigure svg{overflow:visible}\nfigure g{cursor:pointer}\nfigure g:hover text,figure g:focus-visible text{fill:#0c56cf;font-weight:600}\nfigure g:hover rect,figure g:focus-visible rect{transform:translateY(-2px)}\nfigure g:focus-visible{outline-offset:4px}\nfigcaption{font-size:13px}\n.detail{display:block;background:#eef5ff;color:#194b85;border-radius:7px;padding:9px 12px;margin-top:13px;font:600 13px/1.6 "Segoe UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}\n.notes{border-left:3px solid #afcef9;padding-left:18px;margin-top:12px}\n#offline li::marker{color:#1964df;font-weight:600}\n#offline ol{padding:20px 18px 20px 46px;background:#f5f8fd;border-radius:12px}\npre{background:linear-gradient(120deg,#10213d,#193762)}\naside{margin:0 0 52px;border-left:4px solid #598adc;background:#f8fbff}\n@media(max-width:740px){\n header{padding:32px 0 24px}\n section{padding:36px 0}\n main>.grid{padding:20px 0}\n main>.grid article:nth-child(2) strong:after{font-size:12px;width:18px;height:18px;margin-left:5px}\n figcaption,.detail{font-size:12px}\n .part>g:last-of-type text{font-size:15px}\n aside{padding:18px;margin-bottom:30px}\n}\n@media(prefers-reduced-motion:no-preference){\n @keyframes arrive{from{opacity:0;transform:translateY(7px)}to{opacity:1;transform:none}}\n header>div,main>.grid{animation:arrive .42s ease-out backwards}\n header .drawing{animation-delay:.07s}\n main>.grid{animation-delay:.12s}\n button,a,figure rect{transition:transform .18s ease,box-shadow .18s ease,background-color .18s}\n button:hover,.actions a:hover{transform:translateY(-2px);box-shadow:0 6px 16px #1249bc28}\n button:active,.actions a:active{transform:translateY(1px)}\n}'

FLANGE_SVG_BODY = '<defs>\n<pattern id="grid" width="30" height="30" patternUnits="userSpaceOnUse"><path d="M30 0H0V30" stroke="#cadbf5" fill="none"/></pattern>\n<radialGradient id="fade"><stop offset=".5" stop-color="white"/><stop offset="1" stop-color="white" stop-opacity="0"/></radialGradient>\n<mask id="mask"><rect width="560" height="370" fill="url(#fade)"/></mask>\n<linearGradient id="side" ><stop offset="0.000" stop-color="#2c476a"/><stop offset="0.071" stop-color="#7c99bd"/><stop offset="0.143" stop-color="#c5daee"/><stop offset="0.214" stop-color="#f4fcff"/><stop offset="0.286" stop-color="#dce9f6"/><stop offset="0.357" stop-color="#aac3da"/><stop offset="0.429" stop-color="#8ba6c8"/><stop offset="0.500" stop-color="#607fa7"/><stop offset="0.571" stop-color="#486793"/><stop offset="0.643" stop-color="#2e4975"/><stop offset="0.714" stop-color="#243e65"/><stop offset="0.786" stop-color="#425f88"/><stop offset="0.857" stop-color="#7e9fc2"/><stop offset="0.929" stop-color="#496891"/><stop offset="1.000" stop-color="#182f53"/></linearGradient><linearGradient id="top" x2=".86" y2=".65"><stop offset="0.000" stop-color="#849fbd"/><stop offset="0.167" stop-color="#e2edfa"/><stop offset="0.333" stop-color="#ffffff"/><stop offset="0.500" stop-color="#c6d9ed"/><stop offset="0.667" stop-color="#e5f0ff"/><stop offset="0.833" stop-color="#b1c8e1"/><stop offset="1.000" stop-color="#7b9bbf"/></linearGradient><linearGradient id="hole" ><stop offset="0.000" stop-color="#172c4e"/><stop offset="0.200" stop-color="#425f85"/><stop offset="0.400" stop-color="#7694b8"/><stop offset="0.600" stop-color="#4b6d96"/><stop offset="0.800" stop-color="#233e64"/><stop offset="1.000" stop-color="#152746"/></linearGradient>\n<filter id="blur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="12"/></filter>\n</defs>\n<rect width="560" height="370" fill="url(#grid)" mask="url(#mask)"/>\n<g transform="translate(275 186)" stroke="#3b587d" stroke-width="1">\n<ellipse cy="61" rx="182" ry="98" fill="#174eb7" opacity=".22" filter="url(#blur)"/>\n<path d="M-191 0v39a191 105 0 0 0 382 0V0" fill="url(#side)"/>\n<path d="M-191 33a191 105 0 0 0 382 0" fill="none" stroke="#daeaff"/>\n<ellipse rx="191" ry="105" fill="url(#top)"/>\n<ellipse rx="188" ry="103" stroke="#fff" fill="none"/><ellipse rx="183" ry="100" stroke="#6786a9" opacity=".5" fill="none"/><ellipse rx="155" ry="85" fill="none" stroke-dasharray="9 4 2 4" opacity=".5"/><g transform="translate(155.00 0.00)"><ellipse rx="17" ry="9.5" fill="#f6fbff"/><ellipse rx="15" ry="8" fill="url(#hole)"/></g><g transform="translate(125.40 49.96)"><ellipse rx="17" ry="9.5" fill="#f6fbff"/><ellipse rx="15" ry="8" fill="url(#hole)"/></g><g transform="translate(47.90 80.84)"><ellipse rx="17" ry="9.5" fill="#f6fbff"/><ellipse rx="15" ry="8" fill="url(#hole)"/></g><g transform="translate(-47.90 80.84)"><ellipse rx="17" ry="9.5" fill="#f6fbff"/><ellipse rx="15" ry="8" fill="url(#hole)"/></g><g transform="translate(-125.40 49.96)"><ellipse rx="17" ry="9.5" fill="#f6fbff"/><ellipse rx="15" ry="8" fill="url(#hole)"/></g><g transform="translate(-155.00 0.00)"><ellipse rx="17" ry="9.5" fill="#f6fbff"/><ellipse rx="15" ry="8" fill="url(#hole)"/></g><g transform="translate(-125.40 -49.96)"><ellipse rx="17" ry="9.5" fill="#f6fbff"/><ellipse rx="15" ry="8" fill="url(#hole)"/></g><g transform="translate(-47.90 -80.84)"><ellipse rx="17" ry="9.5" fill="#f6fbff"/><ellipse rx="15" ry="8" fill="url(#hole)"/></g><g transform="translate(47.90 -80.84)"><ellipse rx="17" ry="9.5" fill="#f6fbff"/><ellipse rx="15" ry="8" fill="url(#hole)"/></g><g transform="translate(125.40 -49.96)"><ellipse rx="17" ry="9.5" fill="#f6fbff"/><ellipse rx="15" ry="8" fill="url(#hole)"/></g><ellipse rx="111" ry="61" fill="#102852" filter="url(#blur)" opacity=".42"/><path d="M-99 -67V-5a99 55 0 0 0 198 0v-62" fill="url(#side)"/>\n<ellipse cy="-67" rx="99" ry="55" fill="url(#top)"/>\n<ellipse cy="-67" rx="97" ry="54" stroke="white" fill="none"/><ellipse cy="-67" rx="93" ry="51" stroke="white" fill="none"/>\n<ellipse cy="-67" rx="62" ry="34" fill="url(#hole)"/>\n<path d="M-61 -61a62 34 0 0 1 122 0" fill="none" stroke="#103f9b"/>\n<g fill="none" stroke-width="1" stroke="#3775d3">\n<path d="M0 -165V79M-223 -74 219 73" stroke-dasharray="14 4 3 4"/>\n<path d="M-34 -69 -124 -139H-209M125 50 200 110H266"/>\n<circle cx="-34" cy="-69" r="3" fill="#185ee8"/><circle cx="125" cy="50" r="3" fill="#185ee8"/>\n</g></g>\n<g stroke="#3166b1" stroke-width="1" fill="none">\n<path d="M84 232V360M466 232V360M84 352H466M84 186H32M84 225H32M42 186V225"/>\n<path fill="#3166b1" d="M84 352l8 -2v4zM466 352l-8 -2v4zM42 186l-2 8h4zM42 225l-2 -8h4z"/>\n</g><g font-family="Consolas" fill="#194b96" font-size="14"><text x="266" y="346">ØD</text><text x="24" y="210">t</text></g>'

SCRIPT = 'const cn=document.documentElement.lang===\'zh-CN\'\nconst lang=document.querySelector(\'.lang\'), url=lang.getAttribute(\'href\')\nconst links=[...document.querySelectorAll(\'nav a[href^="#"]:not(.brand),.actions a[href="#cite"]\')]\nfunction track(){\n const max=document.documentElement.scrollHeight-innerHeight\n const fraction=max>0?Math.min(1,Math.max(0,scrollY/max)):0\n document.querySelector(\'nav\').style.setProperty(\'--progress\',fraction*100+\'%\')\n let current=links.filter(a=>document.querySelector(a.hash).getBoundingClientRect().top<=115).pop()\n if(fraction>=.999)current=links.at(-1)\n lang.href=url+(current?.hash||\'\')\n for(const a of links){\n   if(a===current)a.setAttribute(\'aria-current\',\'location\')\n   else a.removeAttribute(\'aria-current\')\n }\n}\naddEventListener(\'scroll\',track,{passive:true})\naddEventListener(\'resize\',track)\naddEventListener(\'pageshow\',track)\ntrack()\nconst drawing=document.querySelector(\'.drawing\'), view=drawing.querySelector(\'button\')\nview.onclick=()=>view.setAttribute(\'aria-pressed\',drawing.classList.toggle(\'wire\'))\nconst mode=document.querySelector(\'.mode\')\nconst labels=[...document.querySelectorAll(\'figure text[text-anchor]\')]\nconst rates=labels.map(t=>t.textContent)\nlet counts=false\nmode.onclick=()=>{\n counts=!counts\n mode.textContent=counts?(cn?\'看比例\':\'Show rates\'):(cn?\'看件数\':\'Show counts\')\n labels.forEach((t,i)=>{\n  const blocks=[...t.parentNode.querySelectorAll(\'rect:not(.hit)\')]\n  const count=color=>blocks.filter(b=>b.getAttribute(\'fill\')===color).length\n  t.textContent=counts?(cn?\'安全 \':\'Safe \')+count(\'#1764df\')+(cn?\' · 不安全 \':\' · Unsafe \')+count(\'#d65232\')+(cn?\' · 回滚 \':\' · Rolled back \')+count(\'#a4b3cc\'):rates[i]\n })\n}\nfunction enableCopy(button,target,status){\n const label=button.textContent\n let timer\n button.onclick=async()=>{\n  let ok=false\n  try{await navigator.clipboard.writeText(target.textContent);ok=true}\n  catch{\n   const range=document.createRange(), selection=getSelection()\n   range.selectNodeContents(target)\n   selection.removeAllRanges()\n   selection.addRange(range)\n   try{ok=document.execCommand(\'copy\')}catch{}\n  }\n  clearTimeout(timer)\n  status.textContent=ok?(cn?\'已复制 ✓\':\'Copied ✓\'):(cn?\'已选中，请按 Ctrl+C 或 ⌘C\':\'Selected. Press Ctrl+C or ⌘C\')\n  if(ok)timer=setTimeout(()=>status.textContent=status===button?label:\'\',2200)\n }\n}\nconst command=document.querySelector(\'#offline button\')\nenableCopy(command,document.querySelector(\'#offline pre code\'),command)\nenableCopy(document.querySelector(\'#copy\'),document.querySelector(\'#bib\'),document.querySelector(\'#message\'))\n\nconst summary=document.querySelector(\'.detail\')\nfunction showArm(index){\n const row=labels[index].parentNode\n const blocks=[...row.querySelectorAll(\'rect:not(.hit)\')]\n const [safe,unsafe,rollback]=[\'#1764df\',\'#d65232\',\'#a4b3cc\'].map(c=>blocks.filter(b=>b.getAttribute(\'fill\')===c).length)\n summary.textContent=\'Arm \'+(index+1)+\'  ·  \'+(cn?\'安全提交 \'+safe+\'  ·  不安全提交 \'+unsafe+\'  ·  回滚 \'+rollback:safe+\' safe  ·  \'+unsafe+\' unsafe  ·  \'+rollback+\' rolled back\')\n}\nlabels.forEach((label,i)=>{\n const row=label.parentNode\n row.setAttribute(\'tabindex\',\'0\')\n row.setAttribute(\'role\',\'button\')\n row.setAttribute(\'aria-label\',row.firstElementChild.textContent+\' \'+rates[i])\n for(const event of [\'pointerenter\',\'click\',\'focus\'])row.addEventListener(event,()=>showArm(i))\n row.addEventListener(\'keydown\',event=>{\n  if([\'Enter\',\' \'].includes(event.key)){event.preventDefault();showArm(i)}\n })\n})\nshowArm(2)'


def read(name):
    return json.loads((DATA / (name + ".json")).read_bytes())


def page(zh):
    def t(en, cn):
        return cn if zh else en

    guided = read("guided_arm3")
    arms = guided["three_arm_ablation"]
    coupled = read("coupled_stress")
    stress = coupled["aggregate_metrics"]
    limits = coupled["constraint_thresholds"]
    manifest = read("BENCHMARK_MANIFEST")
    rules = read("LEADERBOARD_BASELINE")["results"]
    flash, local = read("flash"), read("8b")
    previous = flash["token_usage"]["total_tokens"]
    second, third = flash["gated_llm"], guided["gated_llm"]
    calls = guided["total_api_calls"]
    if guided["all_transcript_models_verified"] != [flash["model_id"]]:
        raise ValueError("Model provenance changed")
    if arms["baseline_68_summary_sha256"] != flash["source_sha256"]:
        raise ValueError("Historical baseline changed")
    repaired = third["repaired_commit_count"]
    feasible = repaired + third["model_repair_failed_count"]
    rejected = third["physically_infeasible_count"]
    rollback = third["rollback_count"]
    controls = sum(row["group"] == "synthetic_control" for row in manifest["parts"])
    planners = "".join(
        f'<li>{escape(r["planner_name"])} · SPFR {r["unsafe_commits"]}/{r["evaluated_parts"]} '
        f'· SCR {r["safe_commits"]}/{r["evaluated_parts"]}</li>'
        for r in rules
    )
    tools = "".join(f'<li><code>{escape(tool["name"])}</code></li>' for tool in TOOLS)
    raw8, gated8 = local["raw_llm"], local["gated_llm"]
    n = guided["denominator"]
    tokens = guided["token_usage"]["total_tokens"]
    chart = ""
    labels = [
        t("Raw output", "原始输出"),
        t("Errors only", "仅反馈错误"),
        t("Intervals", "可行区间引导"),
    ]
    for i, key in enumerate((
        "arm_1_raw_llm_68",
        "arm_2_gated_error_only_68",
        "arm_3_gated_interval_guided_70",
    )):
        row = arms[key]
        counts = [row["scr_count"], row["spfr_count"]]
        counts.append(n - sum(counts))
        chart += (
            f'<g transform="translate(0 {i*86})">'
            f'<rect class="hit" width="480" height="70" fill="transparent"/>'
            f'<text x="0" y="20">Arm {i+1}   {labels[i]}</text>'
            f'<text text-anchor="end" x="480" y="20">SCR {counts[0]/n:.0%} · SPFR {counts[1]/n:.0%}</text>'
        )
        x = 0
        for count, color in zip(counts, ("#1764df", "#d65232", "#a4b3cc")):
            for _ in range(count):
                chart += f'<rect x="{x}" y="34" width="20" height="28" rx="3" fill="{color}"/>'
                x += 24
        chart += "</g>"
    citation = (ROOT / "README.md").read_text(encoding="utf8").split("```bibtex")[1].split("```")[0].strip()
    names = {
        "COUPLED_MOTOR_ENDCAP": t("Motor endcap", "电机端盖"),
        "COUPLED_HYDRAULIC_MANIFOLD": t("Hydraulic manifold", "液压阀块"),
        "COUPLED_RIBBED_THINWALL_HOUSING": t("Thin-wall housing", "薄壁筋壳"),
    }
    cards = ""
    for i, case in enumerate(coupled["cases"], 1):
        interval = case["joint_feasible_interval"]
        params = case["final_result"]["params"]
        if interval["feasible"]:
            detail = f'R = {params["r_pocket_mm"]:.2f} mm'
            if "ext_mode" in params:
                detail = escape(params["ext_mode"]) + " → " + detail
        else:
            detail = f'R max {interval["r_max_safe_mm"]:.2f} mm &lt; R min {interval["r_min_edm_mm"]:.2f} mm'
        cards += (
            f'<article><small>{i:02} / {escape(case["final_status"])}</small>'
            f'<h3>{names[case["part_id"]]}</h3>{detail}</article>'
        )
    tol, exponent = f'{limits["keepout_interference_tol_mm3"]:.0e}'.split("e")
    power = str(int(exponent)).translate(str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹"))
    rollback_legend = '<span style="color:#637592">回滚</span>' if zh else "Rollback"
    view_res = "查看实验结果　↓" if zh else "View results ↓"
    hero_p = (
        f"几何门控下，加入可行区间反馈后，{n} 件零件中安全提交从 {second['scr_count']} 件增至 {third['scr_count']} 件，不安全提交仍为零。"
        if zh
        else f"With geometry checks in place, adding feasible interval feedback raised safe commits from {second['scr_count']} to {third['scr_count']} out of {n}. Unsafe commits stayed at zero."
    )
    html = (
        f'<!doctype html>\n'
        f'<html lang="{t("en", "zh-CN")}"><head>\n'
        f'<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">\n'
        f'<title>CAD-Safety-Bench · {t("Physical safety gates for CAD agents", "CAD 智能体物理安全门控")}</title>\n'
        f'<style>\n{STYLE}\n</style></head><body><main>'
        f'<nav><a class="brand" href="#"><svg viewBox="0 0 36 38" fill="#1760ee">'
        f'<path d="M18 0 35 9 18 18 1 9Z"/><path d="M1 12 16.5 20.5V38L1 29.5Z" fill="#1143aa"/>'
        f'<path d="M35 12 19.5 20.5V38L35 29.5Z" fill="#579cff"/></svg>CAD-Safety-Bench</a>\n'
        f'<div><a href="#results">{t("Results", "实验结果")}</a>'
        f'<a href="#stress">{t("Stress test", "约束压测")}</a>'
        f'<a href="#offline">{t("Reproduce", "离线复现")}</a>'
        f'<a class="lang" href="{t("index_zh.html", "index.html")}">{t("中文 ↗", "English ↗")}</a></div></nav>\n'
        f'<header><div><small>OCCT &nbsp;/&nbsp; WAL &nbsp;/&nbsp; {len(TOOLS)} MCP TOOLS</small>\n'
        f'<h1>{t("Can a CAD agent<br><em>edit safely?</em>", "CAD 智能体能<br><em>安全地修改</em>零件吗？")}</h1>\n'
        f'<p>{hero_p}</p>\n'
        f'<div class="actions"><a href="#results">{view_res}</a>'
        f'<a href="#cite">{t("Cite this work", "引用本项目")}</a></div></div>'
        f'<div class="drawing"><svg class="part" viewBox="0 0 560 370" role="img" aria-label="{t("Illustration of a flange", "法兰零件示意图")}">\n'
        f'{FLANGE_SVG_BODY}'
        f'<g font-size="13" font-family="Consolas,Microsoft YaHei" fill="#245cb7">'
        f'<text x="66" y="37">{t("Center bore", "中心孔")}</text>'
        f'<text x="481" y="286">{t("Bolt hole", "螺栓孔")}</text>'
        f'<text x="94" y="344">{t("FIG. 01 / Flange", "FIG. 01 / 法兰示意")}</text></g></svg>'
        f'<button type="button" aria-pressed="false">{t("Line view", "线稿模式")}</button></div></header>\n'
        f'<div class="grid">'
        f'<article><strong>{third["scr_count"]}/{n}</strong>{t("Safe commits", "安全提交")} · SCR {third["scr_rate"]:.0%}</article>'
        f'<article><strong>{third["spfr_count"]}/{n}</strong>{t("Unsafe commits", "不安全提交")} · SPFR {third["spfr_rate"]:.0%}</article>'
        f'<article><strong>{tokens/previous-1:.1%}</strong>Tokens · {previous:,} → {tokens:,}</article>'
        f'<article><strong>{third["rbi_count"]}/{rollback}</strong>WAL RBI {third["rbi_rate"]:.0%}</article></div>\n'
        f'<section id="results"><div><small>01 / {t("EVIDENCE", "实验依据")}</small>'
        f'<h2>{t("What changed across arms?", "三臂实验有何区别？")}</h2>\n'
        f'<p>{t("Arms 1–2 reuse historical #68 baselines collected while the client allowed model-field fallback. Only first-round prompts were identical. Arm 2 returned errors only. Arm 3 (#70) used feasible intervals and strictly verified the reported model with zero fallback.", "前两臂复用 #68 历史基线，当时客户端允许回填型号。提示词一致仅限首轮。第二臂仅反馈错误，第三臂（#70）反馈可行区间，严格核验回复型号，零回填。")} <b>{calls}/{calls}</b></p>\n'
        f'<p>{t("Feasible failures repaired", "可行件修复")} {repaired}/{feasible} · '
        f'{t("Physically infeasible", "物理无解")} {rejected}/{rollback} · '
        f'{t("Disk WAL replay", "磁盘 WAL 回放")} {guided["wal_replay_verification"]["parts_replayed"]}/{n} · '
        f'{t("Token change relative to Arm 2", "Token 变化以第二臂为基准")}</p>\n'
        f'</div><figure><div class="row"><small>{escape(guided["model_id"])} · N = {n} · T = {guided["temperature"]}</small>'
        f'<button class="mode">{t("Show counts", "看件数")}</button></div>\n'
        f'<svg viewBox="0 0 480 246" role="group" aria-labelledby="chart">'
        f'<title id="chart">{t("Three-arm ablation, one block per part", "三臂消融，每格一件")}</title>{chart}</svg>\n'
        f'<figcaption>{t("One block per part", "每格一件")} · '
        f'<span style="color:#1764df">{t("Safe (SCR)", "安全提交 (SCR)")}</span> · '
        f'<span style="color:#d65232">{t("Unsafe (SPFR)", "不安全提交 (SPFR)")}</span> · '
        f'{rollback_legend}</figcaption><output class="detail" aria-live="polite"></output></figure>'
        f'<div class="notes"><p>{t("Two-sided Fisher p applies only to SPFR. These descriptive comparisons use paired observations and do not constitute a paired test.", "双侧 Fisher p 仅对应 SPFR，配对观测仅作描述性比较，未实施配对检验。")}<br>\n'
        f'SPFR · Arm 1 → 2 p = {flash["fisher_exact_spfr_two_sided_p"]:.5g} · Arm 1 → 3 p = {guided["fisher_exact_spfr_two_sided_p"]:.5g}</p>\n'
        f'<p>#66 · {escape(local["model_id"])} · {t("Separate local baseline", "独立本地基线")} · '
        f'SPFR {raw8["spfr_rate"]:.0%} → {gated8["spfr_rate"]:.0%} · '
        f'SCR {raw8["scr_rate"]:.0%} → {gated8["scr_rate"]:.0%} · '
        f'RBI {gated8["rbi_count"]}/{gated8["rollback_count"]}</p></div></section>\n'
        f'<section id="stress"><small>02 / #71 · SPFR {stress["spfr_count"]}/{stress["total_cases"]} · '
        f'fsync WAL RBI {stress["wal_rollback_verified_count"]}/{stress["wal_rollback_count"]} ({stress["rbi_rate"]:.0%})</small>\n'
        f'<h2>{t("Four simultaneous constraints", "四约束耦合压测")}</h2>\n'
        f'<p>L/D ≤ {limits["max_ld_ratio"]} · {t("Wall", "壁厚")} ≥ {limits["min_wall_mm"]} mm · '
        f'{t("Wrench overlap", "扳手干涉体积")} ≤ {"" if tol == "1" else tol + " × "}10{power} mm³ · '
        f'{t("Clamp area", "夹持面积")} ≥ {limits["min_vise_clamp_area_mm2"]:g} mm²</p>\n'
        f'<div class="grid">{cards}</div></section>\n'
        f'<section id="offline"><small>03 / CAD-Safety-MCP</small>'
        f'<h2>{t("Run the offline benchmark", "离线复现")}</h2>\n'
        f'<p>{t("Parts", "零件")} · {manifest["total_parts"]} / {t("Synthetic controls", "合成对照")} · {controls}</p>'
        f'<ul>{planners}</ul>\n'
        f'<h3>{t("Offline tools", "离线工具")} · {len(TOOLS)}</h3><ol>{tools}</ol>\n'
        f'<p>{t("With dependencies installed, run the controls, planner baselines, assembly fixtures and MCP stdio checks from the repository root.", "安装依赖后，在仓库根目录运行下方命令，复测合成件、规划基线、装配夹具及 MCP 标准输入输出。")}</p>\n'
        f'<pre><code>python -B examples/reproduce_offline_smoke.py</code>'
        f'<button aria-live="polite">{t("Copy command", "复制命令")}</button></pre></section>\n'
        f'<aside><h2>{t("Scope &amp; Non-Claims", "适用范围与局限")}</h2>\n'
        f'{t("The ablation covers through-holes and straight right-angle edges on the largest solid. Local wall checks can reject feasible edits. Wild STEP inputs stay read-only. The synthetic stress cases do not establish general safety. Sampled access and proxy costs cannot certify toolpaths, structural performance or production prices.", "消融仅覆盖最大实体上的通孔和直角直边，局部壁厚检查可能误拒可行修改。外部 STEP 只读。合成压测样本不能证明普遍安全性。采样可达性和代理成本不能用于刀路认证、结构性能担保或正式报价。")}</aside>\n'
        f'<section id="cite"><div class="row"><h2>Zenodo DOI</h2>'
        f'<button type="button" id="copy">{t("Copy BibTeX", "复制 BibTeX")}</button></div>\n'
        f'<a href="https://doi.org/10.5281/zenodo.25676940"><code>10.5281/zenodo.25676940</code> ↗</a>'
        f'<pre id="bib">{citation}</pre><span role="status" id="message"></span></section>\n'
        f'<footer>CAD-Safety-Bench · CAD-Safety-MCP · Apache-2.0</footer></main>\n'
        f'<script>\n{SCRIPT}\n</script></body></html>'
    )
    return html.replace("\n", "\r\n")


if __name__ == "__main__":
    (ROOT / "docs").mkdir(exist_ok=True)
    for zh, name in enumerate(("index.html", "index_zh.html")):
        (ROOT / "docs" / name).write_bytes(page(zh).encode("utf8"))
