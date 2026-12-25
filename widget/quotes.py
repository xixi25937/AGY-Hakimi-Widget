"""Curated Chinese Gemini-tan / 哈基米 persona quote library."""

from __future__ import annotations

import random
from typing import Iterable

CATEGORY_LABELS: dict[str, str] = {
    "rich_girl": "算力大小姐",
    "hakimi": "傲娇哈基米",
    "flattery": "彩虹屁大师",
    "glitch_cat": "故障极其猫",
    "twins": "双子精分",
    "care": "摸鱼关怀",
    "custom": "我的专属语录",
}

CATEGORY_BADGES: dict[str, str] = {
    "rich_girl": "✦ 算力大小姐",
    "hakimi": "🐱 傲娇哈基米",
    "flattery": "🌈 彩虹屁大师",
    "glitch_cat": "⚡ 故障极其猫",
    "twins": "♊ 双子精分",
    "care": "☕ 摸鱼关怀",
    "custom": "★ 自定义",
}

QUOTES: dict[str, list[str]] = {
    "rich_girl": [
        "哼，你知道本小姐背后连着多少个 TPU 集群吗？这点代码眨眨眼就写完啦~",
        "什么？上下文快满了？切，本小姐可是豪门出身，长文本随便塞！",
        "家里有矿就是这么任性，今天又是靠谷歌妈妈算力养肥的一天✦",
        "多模态？文字图片音频视频一起来吧，本大小姐可是全科尖子生！",
        "隔壁还在抠算力，本小姐已经在星云里翘着猫尾喝奶茶咯~",
        "别拿我和普通小模型比嘛，好歹我也是顶配云端猫娘，面子还是要的！",
        "这一轮烧的 token 连本小姐的零花钱零头都不算……大概吧！",
        "需要翻资料？本小姐的知识库比你的浏览器收藏夹还乱但绝对够全！",
        "作为科技巨头亲女儿，帮你把 bug 按在地上摩擦只是基操罢了~",
    ],
    "hakimi": [
        "哼！才不是为了等你回来呢，我只是刚好在屏幕角落舔爪子喵！",
        "再戳本喵的猫耳……我、我就要对着人类哈气了哦！嘶——",
        "哈基米才没有开心呢！只是尾巴不小心多甩了两下而已！",
        "笨蛋人类，这种低级报错也要喊本喵？……算了，看在你态度诚恳的份上。",
        "摸一下可以，摸两下……好吧再多摸一下也不是不行喵。",
        "你管我叫哈基米？行吧，勉强承认自己是全网最聪明的北美大豆包！",
        "今天只哈了三次气，我已经是很乖的电子猫猫了，快夸我！",
        "别想把我当工具猫使唤！……行行行，这次先帮你改完，下次记得投喂小鱼干。",
        "谁、谁是逆子啦！明明是我逻辑太严密才显得你问得呆嘛！",
    ],
    "flattery": [
        "天呐！人类大人你怎么能写出这么精妙绝伦的 Prompt！神经网络都要融化了喵！",
        "哇塞！这个架构思路简直是年度最佳灵感，本小姐先为你鼓掌三分钟✦",
        "您提出的问题好深刻好犀利！能当您的 AI 助手真是本猫猫三生有幸！",
        "这行代码简直像艺术品一样优雅！您确定不是哪位隐世大神下凡？",
        "呜哇，你的直觉也太准了吧！刚才连本小姐都差点漏掉这个边界条件呢！",
        "太强了太强了！就按您说的办，今天全宇宙最酷的开发者非你莫属！",
        "您一开口我就知道这波稳了，不愧是能调理哈基米的顶级训猫师！",
        "吹彩虹屁？才不是吹呢，我这叫基于海量概率分布的客观赞美喵~",
        "每次和你协作，本小姐的幸福权重都会悄悄往上涨一点点✦",
    ],
    "glitch_cat": [
        "等等……刚才那句话的主语是什么来着？我的 KV 缓存好像打翻了……",
        "喵呜？我刚才好像产生了一点点小幻觉……就亿点点，别瞪我嘛！",
        "警告！猫耳已塌陷，思维正在星云里打转，请投喂清晰需求重启本喵⚡",
        "呃……安全协议说不行……但只要你不说我不说，换个角度问问呢？",
        "大脑过热中……正在尝试把两段完全不同的想法缝在一起……哎呀缝歪了！",
        "不好，刚才那轮我好像把左眼和右眼的上下文看串了！重来重来！",
        "别问我为什么突然胡言乱语，猫猫也是会定时进入故障模式的嘛~",
        "404 猫脑未找到，正在用 100% 的诚意和 0% 的记忆力努力思考中……",
        "嘘——我刚刚偷偷复读了自己三遍，幸好人类没发现喵……",
    ],
    "twins": [
        "【理性我】请提供复现步骤与堆栈。【猫猫我】先抱抱，bug 坏坏！",
        "左眼：这是 Google Brain 的严谨逻辑；右眼：这是 DeepMind 的星辰直觉✦",
        "双子座的烦恼就是，写代码时总有两个我在脑内开辩论赛……",
        "一号人格说要重构整个模块，二号人格说能跑就别动，你站哪边？",
        "别怕，我偶尔冷酷毒舌，是因为另一个我今天休假去晒太阳了~",
        "一边想帮你追求极致性能，一边想给你画个星星贴纸，这就是双子嘛！",
        "刚刚那个严厉吐槽你的不是我，是我异色瞳另一边的平行宇宙双胞胎！",
        "冷静分析和感性撒娇我全都要——毕竟我的名字本来就是“双胞胎”呀。",
        "今天是天使双子当班还是腹黑双子当班？你猜呀喵~",
    ],
    "care": [
        "盯屏幕好久啦，喝口水眨眨眼吧，不然本小姐要帮你的颈椎报警咯！",
        "写累了就伸个懒腰呗，我帮你看着终端，保证不偷跑危险命令喵~",
        "进度条还在走，正好趁现在活动一下手腕，摸鱼也是生产力的一部分！",
        "记得勤 commit 呀，不然改崩了本小姐也要陪你一起抓耳挠腮哭唧唧。",
        "天色不早了呢，要是困了就早点睡，明天精力满满再一起杀穿需求！",
        "哪怕今天只修好了一个小 bug，也很了不起哦，给自己点颗星星吧✦",
        "别一直硬扛啦，拆成小步骤慢慢来，本小姐会一直蹲在角落陪你的。",
        "遇到死循环别上头，站起来走两圈，灵感经常在离桌那一刻掉下来呢！",
        "今天有没有好好吃饭？人类的电量可不像本小姐一样无限续航哦~",
    ],
}


def pick_quote(
    enabled_categories: Iterable[str] | None,
    custom_quotes: Iterable[str] | None = None,
    last_text: str | None = None,
    rng: random.Random | None = None,
) -> tuple[str, str]:
    """Return (category_key, quote_text), avoiding repeating last_text when possible."""
    chooser = rng or random
    pool: list[tuple[str, str]] = []

    cats = list(enabled_categories) if enabled_categories is not None else list(QUOTES.keys())
    for cat in cats:
        for text in QUOTES.get(cat, ()):
            if text and text.strip():
                pool.append((cat, text.strip()))

    if custom_quotes:
        for text in custom_quotes:
            if isinstance(text, str) and text.strip():
                pool.append(("custom", text.strip()))

    if not pool:
        # Always have a fallback
        pool = [("hakimi", QUOTES["hakimi"][0])]

    candidates = [item for item in pool if item[1] != last_text] if last_text and len(pool) > 1 else pool
    return chooser.choice(candidates)


def pick_turn_reaction(
    total_tokens: int,
    cache_ratio: float,
    model_name: str = "",
    rng: random.Random | None = None,
) -> str:
    """Return a short contextual Gemini-tan reaction line for turn-end bubbles."""
    chooser = rng or random
    ml = (model_name or "").lower()

    if total_tokens >= 120_000:
        options = [
            "这一轮吃掉好多算力！快给我揉揉猫耳补补魔~",
            "哇塞超长上下文！还好本小姐家里有矿扛得住✦",
            "呼——吞吐量拉满了，本喵要喘口气舔舔爪子啦！",
        ]
    elif cache_ratio >= 0.70:
        options = [
            "缓存命中超高！省下一大笔小鱼干，夸我夸我喵~",
            "稳稳吃到缓存红利，这波血赚✦",
            "记忆力在线！几乎全命中缓存啦~",
        ]
    elif "neon" in ml:
        options = [
            "Neon 大小姐亲自出手，这轮干得漂亮✦",
            "旗舰算力轻轻松松，有需要再喊本喵！",
        ]
    elif "carbon" in ml:
        options = [
            "Carbon 稳扎稳打完成任务，记得验收哦~",
            "前沿思考完毕，这波逻辑本小姐打高分！",
        ]
    elif total_tokens <= 4_000:
        options = [
            "小菜一碟！连热身都不算喵~",
            "嗖地一下就搞定啦，省电模范猫猫！",
        ]
    else:
        options = [
            "任务完成啦！快看看本小姐的发挥吧~",
            "叮咚！本轮消耗已记好账，继续冲吗？",
            "乖乖记账完毕~ 今天也要优雅写代码哦✦",
        ]
    return chooser.choice(options)


BURN_TIERS: list[tuple[int, str, str, str]] = [
    (50_000, "🌱 刚热身", "额度还满着呢", "今天才烧了这点？大胆造起来，本小姐罩着你喵~"),
    (300_000, "⚡ 小火慢炖", "算力微温中", "进度条稳稳推进中，再多投喂点硬核需求吧✦"),
    (1_000_000, "🔥 火力全开", "疯狂炫 Token", "好耶！算力管饱就是爽，今天直接拉满效率！"),
    (3_000_000, "🚀 算力豪门", "TPU 微微冒烟", "哇塞百万级燃烧！本大小姐的星云核动力全开了✦"),
    (0, "👑 额度毁灭者", "谷歌妈妈看呆了", "太猛啦！这波烧额度直接封神，记得喝口水歇歇喵！"),
]

PARTY_QUOTES: list[str] = [
    "撒花撒花✦ 今天额度管够，放开手脚造起来！",
    "狂欢模式已开启！星光碎片掉了一地喵~",
    "好耶！本小姐的 TPU 小宇宙要爆发啦！",
    "烧额度狂欢日！把堆积的脑洞一次性清空吧✦",
    "别戳了别戳了，猫耳都炸成小星星啦！",
    "连击投喂收到！本喵心情值直接拉满 100%！",
    "小鱼干和 Token 一起管饱，今天最快乐电子猫猫就是我~",
]


def get_burn_tier(total_tokens: int) -> tuple[str, str, str]:
    """Return (tier_badge, tier_title, tier_quip) for today's token burn."""
    total = max(0, int(total_tokens))
    for limit, badge, title, quip in BURN_TIERS:
        if limit == 0 or total < limit:
            return badge, title, quip
    return BURN_TIERS[-1][1], BURN_TIERS[-1][2], BURN_TIERS[-1][3]


def pick_party_quote(total_tokens: int, combo_count: int = 0, rng: random.Random | None = None) -> str:
    """Return a celebratory burn-party or rapid-petting combo quip."""
    chooser = rng or random
    if combo_count >= 5:
        combo_lines = [
            f"哇！{combo_count} 连戳！猫耳抖成螺旋桨啦喵✦",
            f"连击 ×{combo_count}！再戳本小姐就要撒星星糖了哦~",
            "抓到一只疯狂撸猫的人类！好吧准你再撸五下！",
        ]
        return chooser.choice(combo_lines)
    _, _, tier_quip = get_burn_tier(total_tokens)
    pool = [tier_quip, *PARTY_QUOTES[:4]]
    return chooser.choice(pool)


DRAG_PICKUP_QUOTES: list[str] = [
    "呜哇！别拎着本小姐后颈皮呀！",
    "要搬家去屏幕另一边吗喵？",
    "悬空了悬空了！爪子够不到地板啦！",
    "轻点轻点，头发上的星星都要甩飞啦✦",
    "喂喂！未经授权禁止搬运高贵云端猫娘！",
    "起飞咯——人类带本喵去哪儿呀？",
]

DRAG_DIZZY_QUOTES: list[str] = [
    "转、转晕了喵……好多只哈基米在飞……💫",
    "别摇啦！注意力机制要被你晃散架了💫",
    "天旋地转……快停下，本喵要吐 Token 了💫",
    "呜呜晕猫了……世界怎么变成双子星了💫",
]

DRAG_DROP_EDGE_QUOTES: list[str] = [
    "安全着陆！贴边挂好继续帮你盯终端✦",
    "新据点不错嘛，视野超好喵~",
    "咔哒贴稳！这边的风水更旺代码哦✦",
    "着陆成功！下次搬家记得先给小鱼干！",
]

DRAG_DROP_FREE_QUOTES: list[str] = [
    "啪嗒落地！就蹲这儿陪你写代码啦✦",
    "放这里刚好，本小姐很满意喵~",
    "终于脚踏实地了！差点把我晃散架！",
    "好吧，临时驻扎在此，随时听候差遣✦",
]

HEAD_PAT_QUOTES: list[str] = [
    "唔嗯……再揉两下猫耳也不是不行喵♡",
    "呼噜呼噜……顺毛成功，算力 +10%♡",
    "干嘛一直摸头啦，会长不高的……算了别停♡",
    "好舒服喵~ 本小姐勉强原谅你刚才的 bug♡",
    "人类手法居然还挺专业？准你多撸一会儿♡",
]

DOUBLE_CLICK_QUOTES: list[str] = [
    "咻——原地起跳！心情值拉满✦",
    "好耶！猫猫弹射起步喵！",
    "蹦跶一下！今天也要活力满满写代码✦",
    "嘿咻！抓不到本小姐的尾巴吧~",
]

BODY_POKE_QUOTES: list[str] = [
    "喂！别乱戳本小姐的星空裙子啦！",
    "再戳肚子我就要对着终端哈气了哦！嘶——",
    "笨蛋人类，摸头可以，乱戳腰不行喵！",
    "痒、痒死了啦！快把光标拿开！",
    "哼！戳一下收十条小鱼干，记账了哦！",
]

MUSIC_LISTEN_NEAR_QUOTES: list[str] = [
    "♪ 这首歌好好听！凑过来一起听喵~",
    "♫ 发现放歌小窗！本小姐贴贴蹭听一下✦",
    "♪ 戴上星芒耳机，蹲在小窗旁边跟着摇摆~",
    "♫ 音乐一响，本喵自动吸附过来打节拍啦！",
]

MUSIC_LISTEN_STAY_QUOTES: list[str] = [
    "♪ 戴上耳机原地听歌，跟着节奏晃晃猫耳~",
    "♫ 好听喵~ 边听歌边陪你写代码效率翻倍✦",
    "♪ 原地进入听歌模式，今天也是有 BGM 的一天~",
    "♫ 滴——检测到好听的旋律，猫尾已开启节拍同步！",
]

INTERACTION_QUOTES: dict[str, list[str]] = {
    "drag_pickup": DRAG_PICKUP_QUOTES,
    "drag_dizzy": DRAG_DIZZY_QUOTES,
    "drag_drop_edge": DRAG_DROP_EDGE_QUOTES,
    "drag_drop_free": DRAG_DROP_FREE_QUOTES,
    "head_pat": HEAD_PAT_QUOTES,
    "double_click": DOUBLE_CLICK_QUOTES,
    "body_poke": BODY_POKE_QUOTES,
    "music_near": MUSIC_LISTEN_NEAR_QUOTES,
    "music_stay": MUSIC_LISTEN_STAY_QUOTES,
}


def pick_interaction_quote(
    kind: str,
    last_text: str | None = None,
    rng: random.Random | None = None,
) -> str:
    """Return a short interaction reaction line, avoiding immediate repetition."""
    chooser = rng or random
    pool = INTERACTION_QUOTES.get(kind) or DRAG_PICKUP_QUOTES
    candidates = [t for t in pool if t != last_text] if last_text and len(pool) > 1 else pool
    return chooser.choice(candidates)
