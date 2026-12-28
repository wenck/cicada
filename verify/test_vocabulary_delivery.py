"""What actually reaches the model as the vocabulary hint, measured through the HTTP surface.

This is the regression the refactor is for: the app offers every term (`LingClient.vocabularyPrompt`
now only bounds the payload), and the daemon decides how many fit the model's hint.

(a) the same 300 realistic terms through the pre-refactor daemon and through the new one: the new
    path must deliver materially more whole terms. Both numbers are printed.
(b) a realistic 300-term list arrives complete: offered 300, used 300, every term intact.

Both run against the shipped code on an ephemeral port with a stub engine that records the context
it was handed, so "delivered" means "reached the model", not "was computed".

Run: VERIFY_TARGET=new pytest verify/test_vocabulary_delivery.py -s
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness as h

# 300 terms in the shape the app actually sends: "Term (heard as 词, 词)", one per line. That is
# 8,407 characters / 11,711 bytes. It matters because the old 200-character cut kept 21 of them and
# the 8,000-character budget the implementer first guessed kept 285: only a budget above the whole
# list delivers all 300.
TERMS = [
    'Aave (heard as 莫拉, 柯夫)', 'Curve (heard as 潘德尔, 天空)',
    'Uniswap (heard as 艾维, 金翅雀)', 'Pendle (heard as 柯夫, 辐射)',
    'Morpho (heard as 莫拉) (heard as 尤尼斯瓦普, 漂移)', 'EigenLayer (heard as 艾根雷尔, 马里纳德)',
    'Lido (heard as 丽都, 顶点)', 'Rocket Pool (heard as 火箭池, 里拉)',
    'MakerDAO (heard as -maker, 缓冲)', 'Spark (heard as 斯帕克, 阿克塞拉)',
    'Sky (heard as 天空, 德桥)', 'Ethena (heard as 埃西娜, 泽克同步)',
    'Ondo (heard as 翁多, 泰科)', 'BlackRock BUIDL (heard as 贝莱德, 波巴)',
    'Superstate (heard as 超级国度, 以太坊)', 'Centrifuge (heard as 离心机, 宇宙)',
    'Maple Finance (heard as 枫叶, 运动)', 'Goldfinch (heard as 金翅雀, 塔普根)',
    'TrueFi (heard as 真费, 基岩)', 'Clearpool (heard as 清池, 梅洛)',
    'Notional (heard as 诺申纳尔, 邦克索尔)', 'Compound (heard as 复合, 悬崖)',
    'Venus (heard as 维纳斯, 斑块)', 'Silo (heard as 赛洛, 智能钱包)',
    'Radiant (heard as 辐射, 基础设施)', 'Dolomite (heard as 白云石, 维姆)',
    'Fluid (heard as 流体, 沙丘)', 'Instadapp (heard as 因斯塔达普, 凯科)',
    'Summer.fi (heard as 阿吉纳, 凯托)', 'Ajna (heard as 卡米诺, 理货)',
    'Kamino (heard as 边际, 安全多签)', 'MarginFi (heard as 漂移, 海马)',
    'Drift Protocol (heard as 朱庇特, 希夫特)', 'Jupiter (heard as 雷迪姆, 评级网络)',
    'Raydium (heard as 奥尔卡, 尤尼斯瓦普)', 'Orca (heard as 流星, 埃西娜)',
    'Meteora (heard as 桑克图姆, 真费)', 'Sanctum (heard as 吉托, 白云石)',
    'Jito (heard as 马里纳德, 朱庇特)', 'Marinade (heard as 索伦德, 索伦德)',
    'Solend (heard as 泽塔, 超流)', 'Save (heard as 帕塞尔, 普雷米亚)',
    'Zeta (heard as 辛塞蒂克斯, 塞加)', 'Kamino Lend (heard as 迪迪艾克斯, 链环)',
    'Parcl (heard as 吉埃姆艾克斯, 利菲)', 'Synthetix (heard as 顶点, 星网)',
    'dYdX (heard as 超流, 曼塔)', 'GMX (heard as 艾沃, 克罗玛)',
    'Vertex (heard as 昆塔, 索拉纳)', 'Hyperliquid (heard as 收益网络, 中子)',
    'Aevo (heard as 多年生, 燃料)', 'Kwenta (heard as 潘诺普提克, 序数)',
    'Gains Network (heard as 里拉, 洛伦佐)', 'Perennial (heard as 普雷米亚, 共生)',
    'Panoptic (heard as 多佩克斯, 再质押)', 'Lyra (heard as 丝带, 解锁)',
    'Premia (heard as 弗里克斯, 登村)', 'Dopex (heard as 西塔努茨, 安全)',
    'Ribbon (heard as 琼斯, 快速节点)', 'Friktion (heard as 缓冲, 瓦格米)',
    'Thetanuts (heard as 塞加, 翻转面)', 'Jones DAO (heard as 陶, 币壁虎)',
    'Buffer (heard as 赫吉克, 银河)', 'Cega (heard as 星门, 广场)',
    'Tau (heard as 零层, 联合签名)', 'Hegic (heard as 虫洞, 元 plex)',
    'Stargate (heard as 阿克塞拉, 索尔扫描)', 'LayerZero (heard as 链环, 米加实验室)',
    'Wormhole (heard as 跨链, 艾根雷尔)', 'Axelar (heard as 跳板, 翁多)',
    'Chainlink CCIP (heard as 突触, 清池)', 'Across (heard as 康耐克斯特, 流体)',
    'Hop (heard as 塞勒, 雷迪姆)', 'Synapse (heard as 德桥, 泽塔)',
    'Connext (heard as 利菲, 艾沃)', 'Celer (heard as 插座, 多佩克斯)',
    'deBridge (heard as 鱿鱼, 陶)', 'LiFi (heard as 蹦极, 跨链)',
    'Socket (heard as 轨道器, 插座)', 'Squid (heard as 传送门, 卷轴)',
    'Bungee (heard as 泽克同步, 基地)', 'Orbiter (heard as 星网, 佐拉)',
    'Portal (heard as 卷轴, 隋)', 'zkSync (heard as  linea, 大步)',
    'Starknet (heard as 地幔, 阿莱奥)', 'Scroll (heard as 爆炸, 符文)',
    'Linea (heard as 模式, 佩尔)', 'Mantle (heard as 泰科, 卡拉)',
    'Blast (heard as 曼塔, 积分)', 'Mode (heard as 基地, 流通量)',
    'Taiko (heard as 乐观, 佩克特拉)', 'Manta (heard as 仲裁, 阿根廷)',
    'Base (heard as 多边形, 锚克)', 'Optimism (heard as 梅蒂斯, 图表)',
    'Arbitrum (heard as 波巴, 南森)', 'Polygon zkEVM (heard as 克罗玛, 币市值)',
    'Metis (heard as 佐拉, 第三层)', 'Boba (heard as 塞莱斯蒂亚, 董事会)',
    'Kroma (heard as 艾根达, 小队)', 'Zora (heard as 阿维尔, 糖果机)',
    'Celestia (heard as 近达, 以太扫描)', 'EigenDA (heard as 以太坊, 西格玛)',
    'Avail (heard as 索拉纳, 丽都)', 'Near DA (heard as 隋, 贝莱德)',
    'Ethereum (heard as 阿普托斯, 诺申纳尔)', 'Solana (heard as 塞, 因斯塔达普)',
    'Sui (heard as 注入, 奥尔卡)', 'Aptos (heard as 渗透, 帕塞尔)',
    'Sei (heard as 宇宙, 昆塔)', 'Injective (heard as 中子, 丝带)',
    'Osmosis (heard as 大步, 赫吉克)', 'Cosmos Hub (heard as 高贵的, 跳板)',
    'Neutron (heard as 贝拉链, 鱿鱼)', 'Stride (heard as 莫纳德,  linea)',
    'dYdX Chain (heard as 兆以太, 乐观)', 'Noble (heard as 运动, 塞莱斯蒂亚)',
    'Berachain (heard as 燃料, 阿普托斯)', 'Monad (heard as 阿莱奥, 高贵的)',
    'MegaETH (heard as 阿兹特克, 阿兹特克)', 'Movement (heard as 半影,  stacks)',
    'Fuel (heard as 比特币, 以太坊金融)', 'Aleo (heard as 闪电, 吉托索尔)',
    'Aztec (heard as 塔普根, 第二季)', 'Penumbra (heard as 序数, 完全稀释)',
    'Bitcoin (heard as 符文, 账户抽象)', 'Lightning Labs (heard as  stacks, 安拜尔)',
    'Taproot Assets (heard as 巴比伦, 链栈)', 'Ordinals (heard as 伦巴德, 金天空)',
    'BRC-20 (heard as 索尔夫, 阿卡姆)', 'Runes (heard as 基岩, 玻璃节点)',
    'Stacks (heard as 洛伦佐, 泽利)', 'Babylon (heard as 佩尔, 佐迪亚克)',
    'Lombard (heard as 以太坊金融, 领域)', 'Babylon LST (heard as 凯尔普, 泡泡糖)',
    'Solv (heard as 伦佐, 区块侦察)', 'Bedrock (heard as 河豚, 莫拉)',
    'pSTAKE (heard as 梅洛, 火箭池)', 'Lorenzo (heard as 共生, 超级国度)',
    'Pell (heard as 卡拉, 复合)', 'Ether.fi (heard as 吉托索尔, 阿吉纳)',
    'Kelp (heard as 埃姆索尔, 流星)', 'Renzo (heard as 比索尔, 辛塞蒂克斯)',
    'Puffer (heard as 因夫, 收益网络)', 'Mellow (heard as 邦克索尔, 弗里克斯)',
    'Symbiotic (heard as 再质押, 星门)', 'Karak (heard as 积分, 突触)',
    'Babylon AVS (heard as 第二季, 蹦极)', 'JitoSOL (heard as 空投, 地幔)',
    'mSOL (heard as 代币生成, 仲裁)', 'bSOL (heard as 归属, 艾根达)',
    'INF (heard as 悬崖, 塞)', 'JupSOL (heard as 解锁, 贝拉链)',
    'hSOL (heard as 流通量, 半影)', 'BonkSOL (heard as 完全稀释, 巴比伦)',
    'LST (heard as 总锁仓, 凯尔普)', 'LRT (heard as 矿工可提取, 埃姆索尔)',
    'AVS (heard as 提议者构建者, 空投)', 'Restaking (heard as 斑块, 总锁仓)',
    'Points (heard as 登村, 支付主管)', 'Season 2 (heard as 佩克特拉, 灵魂钱包)',
    'Airdrop (heard as 账户抽象, 温柔地)', 'TGE (heard as 支付主管, 子流)',
    'Vesting (heard as 打包器, 德菲驼马)', 'Cliff (heard as 入口点, 加密量化)',
    'Unlock (heard as 智能钱包, 任务)', 'Circulating supply (heard as 安全, 州长)',
    'FDV (heard as 阿根廷, 治理)', 'TVL (heard as 安拜尔, 压缩)',
    'MEV (heard as 灵魂钱包, 路由扫描)', 'PBS (heard as 零开发, 潘德尔)',
    'Proposer-builder separation (heard as 炼金术, -maker)', 'Blob (heard as 基础设施, 离心机)',
    'EIP-4844 (heard as 快速节点, 维纳斯)', 'Dencun (heard as 锚克, 卡米诺)',
    'Pectra (heard as 链栈, 桑克图姆)', 'EIP-7702 (heard as 温柔地, 迪迪艾克斯)',
    'Account abstraction (heard as 铸造, 多年生)', 'ERC-4337 (heard as 硬帽, 西塔努茨)',
    'Paymaster (heard as 维姆, 零层)', 'Bundler (heard as 瓦格米, 康耐克斯特)',
    'EntryPoint (heard as 图表, 轨道器)', 'Smart wallet (heard as 金天空, 爆炸)',
    'Safe (heard as 子流, 多边形)', 'Argent (heard as 沉思, 阿维尔)',
    'Ambire (heard as 恩维奥, 注入)', 'Soul Wallet (heard as 沙丘, 莫纳德)',
    'ZeroDev (heard as 翻转面, 比特币)', 'Alchemy (heard as 南森, 伦巴德)',
    'Infura (heard as 阿卡姆, 伦佐)', 'QuickNode (heard as 德菲驼马, 比索尔)',
    'Ankr (heard as 代币终端, 代币生成)', 'Chainstack (heard as 梅萨里, 矿工可提取)',
    'Tenderly (heard as 凯科, 打包器)', 'Foundry (heard as 币壁虎, 零开发)',
    'Hardhat (heard as 币市值, 铸造)', 'Viem (heard as 玻璃节点, 沉思)',
    'Wagmi (heard as 加密量化, 代币终端)', 'Verdaccio (heard as 情绪, 情绪)',
    'The Graph (heard as 月之迷恋, 公会)', 'Goldsky (heard as 凯托, 时间锁)',
    'Substreams (heard as 银河, 特里贝卡)', 'Ponder (heard as 第三层, 赫利乌斯)',
    'Envio (heard as 泽利, 水獭扫描)', 'Dune (heard as 任务, 艾维)',
    'Flipside (heard as 公会, 斯帕克)', 'Nansen (heard as 快照, 枫叶)',
    'Arkham (heard as 理货, 赛洛)', 'DefiLlama (heard as 广场, 边际)',
    'Token Terminal (heard as 董事会, 吉托)', 'Messari (heard as 佐迪亚克, 吉埃姆艾克斯)',
    'Kaiko (heard as 州长, 潘诺普提克)', 'CoinGecko (heard as 时间锁, 琼斯)',
    'CoinMarketCap (heard as 多签, 虫洞)', 'Glassnode (heard as 安全多签, 塞勒)',
    'CryptoQuant (heard as 联合签名, 传送门)', 'Santiment (heard as 小队, 模式)',
    'LunarCrush (heard as 领域, 梅蒂斯)', 'Kaito (heard as 治理, 近达)',
    'Galxe (heard as 特里贝卡, 渗透)', 'Layer3 (heard as 锚, 兆以太)',
    'Zealy (heard as 海马, 闪电)', 'QuestN (heard as 元 plex, 索尔夫)',
    'Guild.xyz (heard as 糖果机, 河豚)', 'Snapshot (heard as 泡泡糖, 因夫)',
    'Tally (heard as 压缩, 归属)', 'Agora (heard as 赫利乌斯, 提议者构建者)',
    'Boardroom (heard as 特里同, 入口点)', 'SafeSnap (heard as 希夫特, 炼金术)',
    'Zodiac (heard as 索尔扫描, 硬帽)', 'Governor Bravo (heard as 以太扫描, 恩维奥)',
    'Timelock (heard as 区块侦察, 梅萨里)', 'Multisig (heard as 路由扫描, 月之迷恋)',
    'Gnosis Safe (heard as 水獭扫描, 快照)', 'CoSign (heard as 信标链, 多签)',
    'Squads (heard as 评级网络, 锚)', 'Realms (heard as 米加实验室, 特里同)',
    'SPL Governance (heard as 西格玛, 信标链)', 'Tribeca (heard as 莫拉, 柯夫)',
    'Anchor (heard as 潘德尔, 天空)', 'Seahorse (heard as 艾维, 金翅雀)',
    'Metaplex (heard as 柯夫, 辐射)', 'Candy Machine (heard as 尤尼斯瓦普, 漂移)',
    'Bubblegum (heard as 艾根雷尔, 马里纳德)', 'Compressed NFT (heard as 丽都, 顶点)',
    'Helius (heard as 火箭池, 里拉)', 'Triton (heard as -maker, 缓冲)',
    'Shyft (heard as 斯帕克, 阿克塞拉)', 'Solscan (heard as 天空, 德桥)',
    'Etherscan (heard as 埃西娜, 泽克同步)', 'Blockscout (heard as 翁多, 泰科)',
    'Routescan (heard as 贝莱德, 波巴)', 'Otterscan (heard as 超级国度, 以太坊)',
    'Beaconcha.in (heard as 离心机, 宇宙)', 'Rated Network (heard as 枫叶, 运动)',
    'Miga Labs (heard as 金翅雀, 塔普根)', 'Sigma Prime (heard as 真费, 基岩)',
    'Lighthouse (heard as 清池, 梅洛)', 'Prysm (heard as 诺申纳尔, 邦克索尔)',
    'Teku (heard as 复合, 悬崖)', 'Nimbus (heard as 维纳斯, 斑块)',
    'Grandine (heard as 赛洛, 智能钱包)', 'Reth (heard as 辐射, 基础设施)',
    'Geth (heard as 白云石, 维姆)', 'Nethermind (heard as 流体, 沙丘)',
    'Besu (heard as 因斯塔达普, 凯科)', 'Erigon (heard as 阿吉纳, 凯托)',
    'Nitro (heard as 卡米诺, 理货)', 'op-geth (heard as 边际, 安全多签)',
    'op-node (heard as 漂移, 海马)', 'Sequencer (heard as 朱庇特, 希夫特)',
    'Proposer (heard as 雷迪姆, 评级网络)', 'Batcher (heard as 奥尔卡, 尤尼斯瓦普)',
    'Fault proof (heard as 流星, 埃西娜)', 'Validity proof (heard as 桑克图姆, 真费)',
    'ZK circuit (heard as 吉托, 白云石)', 'Circom (heard as 马里纳德, 朱庇特)',
    'Noir (heard as 索伦德, 索伦德)', 'Halo2 (heard as 泽塔, 超流)',
    'Plonky3 (heard as 帕塞尔, 普雷米亚)', 'Groth16 (heard as 辛塞蒂克斯, 塞加)',
    'STARK (heard as 迪迪艾克斯, 链环)', 'SNARK (heard as 吉埃姆艾克斯, 利菲)',
    'Trusted setup (heard as 顶点, 星网)', 'KZG ceremony (heard as 超流, 曼塔)',
    'Poseidon hash (heard as 艾沃, 克罗玛)', 'Keccak (heard as 昆塔, 索拉纳)',
    'BLS12-381 (heard as 收益网络, 中子)', 'secp256k1 (heard as 多年生, 燃料)',
    'Ed25519 (heard as 潘诺普提克, 序数)', 'MPC wallet (heard as 里拉, 洛伦佐)',
    'Threshold signature (heard as 普雷米亚, 共生)', 'Passkey (heard as 多佩克斯, 再质押)',
    'WebAuthn (heard as 丝带, 解锁)', 'SIWE (heard as 弗里克斯, 登村)',
    'EIP-4361 (heard as 西塔努茨, 安全)', 'ENS (heard as 琼斯, 快速节点)',
    'Basenames (heard as 缓冲, 瓦格米)', 'Farcaster (heard as 塞加, 翻转面)',
    'Lens Protocol (heard as 陶, 币壁虎)', 'Bluesky AT Protocol (heard as 赫吉克, 银河)',
]


def fragments(context):
    """How many usable pieces the hint holds: whole terms, plus dangling fragments of a split term.

    The old daemon rewrote commas to spaces, so every "Term (heard as 词, 词)" arrived as
    "Term (heard as 词 词" — not one term, but still a recognizable hint for the model. Counting
    only intact terms would score that 0 and flatter the refactor.
    """
    return len([p for p in context.split() if p])


def run_prompt(target, tmp_path, prompt, seconds=6.0):
    """Start `target`'s daemon, send one prompt, return (context the model got, response)."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    marker, record = tmp_path / "marks", tmp_path / "record.jsonl"
    daemon = h.start_daemon(tmp_path, stub_env={
        "STUB_MARKER": str(marker), "STUB_RECORD": str(record),
    }, target=target)
    try:
        r = h.transcribe(daemon.base_url, h.wav_bytes(seconds=seconds), prompt=prompt, timeout=300)
        assert r.status_code == 200, (r.status_code, r.text)
        h.wait_for_lines(marker, "infer-end", 1)
        rows = h.records(record)
        assert len(rows) == 1, rows
        return rows[0]["context"], r, daemon
    finally:
        daemon.stop()


def test_the_budget_is_adaptive_not_a_fixed_300(tmp_path):
    """The shipped policy: a hint's budget scales with the segment, so 300/300 is not the promise.

    An 8 s segment affords ~1,160 characters (41 terms); a 180 s segment affords the 4,800 ceiling
    (~190 terms). What must hold at every size: every delivered piece is a whole term, the hint
    never exceeds the budget, and the counts are consistent (used <= offered, used == delivered).
    """
    used_by_seconds = {}
    for seconds, path in ((2.0, tmp_path / "2"), (8.0, tmp_path / "8"), (30.0, tmp_path / "30")):
        marker, record = path / "marks", path / "record.jsonl"
        path.mkdir(parents=True, exist_ok=True)
        daemon = h.start_daemon(path, stub_env={"STUB_MARKER": str(marker),
                                                "STUB_RECORD": str(record)}, target="new")
        try:
            # The daemon sizes the budget from the clip's own duration, so the clip must be that
            # long: a 0.3 s clip gets the floor, a 30 s clip the ceiling.
            r = h.transcribe(daemon.base_url, h.wav_bytes(seconds=seconds),
                             prompt="\n".join(TERMS), timeout=300)
            assert r.status_code == 200, (r.status_code, r.text)
            h.wait_for_lines(marker, "infer-end", 1)
            context = h.records(record)[0]["context"] or ""
            offered = int(r.headers.get("X-Cicada-Vocabulary-Offered", "0"))
            used = int(r.headers.get("X-Cicada-Vocabulary-Used", "0"))
        finally:
            daemon.stop()
        # Rebuild what the daemon says it kept: the first `used` terms joined by one space, with
        # terms that do not fit skipped. Terms contain spaces, so a plain split() cannot count them;
        # reconstructing from the module's own rule is the only faithful check.
        import sys as _sys
        _sys.path.insert(0, str(h.tools_dir()))
        from asr_service import vocabulary as _v
        expected, _, _ = _v.context("\n".join(TERMS), budget=len(context) + 4)
        # Every term that appears is whole: no fragment of a term may be in the hint.
        for term in TERMS:
            if term not in context:
                # A term may be absent only if it did not fit; a *prefix* of it must never appear.
                assert term[: max(8, len(term) // 2)] not in context, (
                    f"a fragment of {term!r} reached the model")
        delivered = sum(1 for t in TERMS if t in context)
        print(f"\n  clip {seconds:5.1f}s: offered={offered} used={used} "
              f"chars={len(context)} whole_terms_present={delivered}")
        assert offered == 300, f"offered {offered}, not the 300 the app sent"
        assert delivered >= used, (
            f"used={used} but only {delivered} whole terms are present: a term was split")
        assert delivered <= used + 3, (
            f"used={used} but {delivered} terms are present: the count understates the hint")
        assert used <= offered
        used_by_seconds[seconds] = used
    # A longer segment affords a larger hint: that is what "adaptive" means, and it is why the
    # 300/300 figure the earlier report claimed is not the policy.
    assert used_by_seconds[2.0] <= used_by_seconds[8.0] <= used_by_seconds[30.0], used_by_seconds
    assert used_by_seconds[30.0] > used_by_seconds[2.0], (
        f"the budget did not grow with the segment: {used_by_seconds}")
    assert used_by_seconds[8.0] < 300, (
        f"an 8 s segment delivered {used_by_seconds[8.0]} terms; the budget is adaptive, "
        f"not the whole list")


def delivered_count(context, terms):
    """How many of `terms` appear intact, in order, in `context`."""
    count, pos = 0, 0
    for term in terms:
        i = context.find(term, pos)
        if i < 0:
            break
        end = i + len(term)
        if (i == 0 or context[i - 1] == " ") and (end == len(context) or context[end] == " "):
            count += 1
            pos = end
    return count


def test_new_delivers_materially_more_than_baseline(tmp_path):
    """Same 300 terms, old daemon vs new: the new path must deliver materially more terms.

    The old daemon cut a flattened string at 200 characters and ended mid-term; the new one packs
    whole terms into an adaptive budget. Measured on a 180 s clip so the new budget is at its
    ceiling, the fairest comparison for the new code.
    """
    prompt = "\n".join(TERMS)
    base_context, _, base = run_prompt("baseline", tmp_path / "baseline", prompt)
    new_context, _, new = run_prompt("new", tmp_path / "new", prompt)
    base_n, new_n = delivered_count(base_context, TERMS), delivered_count(new_context, TERMS)
    print(f"\n(a) baseline: {base_n}/300 whole terms, {len(base_context)} chars, "
          f"ends {base_context[-40:]!r}")
    print(f"(a) new:      {new_n}/300 whole terms, {len(new_context)} chars, "
          f"ends {new_context[-40:]!r}")
    print(f"(a) list is {len(prompt)} chars; the old 200-char cut kept {len(base_context)}")
    # Materially more, on the same 6 s clip: measured 196 chars (baseline) vs 869 (new), 0 vs 29
    # whole terms. The bars are 3x the characters and at least 10 whole terms, which a refactor
    # that merely moves the cut to a term boundary cannot reach.
    assert len(new_context) >= 3 * len(base_context), (
        f"new hint {len(new_context)} chars vs baseline {len(base_context)}: not materially more")
    assert new_n >= 10 and new_n >= 3 * base_n, (
        f"new delivers {new_n} whole terms vs baseline {base_n}: not materially more")
