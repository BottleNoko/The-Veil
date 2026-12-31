"use strict";
(function initializeCharacterSheet(global) {
    "use strict";
    const STORAGE_KEY = "ai-trpg:coc7-character-cards";
    const ACTIVE_STORAGE_KEY = "ai-trpg:coc7-active-character";
    const RULE_SETTINGS_STORAGE_KEY = "ai-trpg:coc7-character-rule-settings";
    const USER_SKILL_BASES_STORAGE_KEY = "ai-trpg:coc7-skill-base-settings";
    const RULESET_ID = "coc7";
    /**
     * 卡的规则集归属归一。
     *
     * 历史卡可能没有 ``rulesetId``（线上老房间、未跑迁移的卡），缺字段 / 空串
     * 一律视为默认插件（本模块），只有明确写成其它 id 才会被判成外部卡。
     * 所有比较都必须走这里，禁止在别处写 ``|| "未知"`` 之类的分叉。
     */
    function normalizeRulesetId(raw) {
        return String(raw ?? "").trim().toLowerCase() || RULESET_ID;
    }
    const ATTRIBUTE_KEYS = ["STR", "DEX", "SIZ", "APP", "CON", "INT", "POW", "EDU", "LUC"];
    const PLAYER_UNBOUND_LABEL = "未绑定玩家";
    const ATTRIBUTE_LABELS = {
        STR: "力量",
        DEX: "敏捷",
        SIZ: "体型",
        APP: "外貌",
        CON: "体质",
        INT: "智力",
        POW: "意志",
        EDU: "教育",
        LUC: "幸运"
    };
    const DEFAULT_ATTRIBUTE_ROLLS = {
        STR: "3d6x5",
        DEX: "3d6x5",
        SIZ: "(2d6+6)x5",
        APP: "3d6x5",
        CON: "3d6x5",
        INT: "(2d6+6)x5",
        POW: "3d6x5",
        EDU: "(2d6+6)x5",
        LUC: "3d6x5"
    };
    const DEFAULT_RULE_SETTINGS = {
        attributeRatioPercent: 20,
        maxCardsPerUser: 5,
        weaponSlotCount: 5,
        allowSkillBaseEdit: false,
        attributeRolls: DEFAULT_ATTRIBUTE_ROLLS
    };
    const STATUS_FIELD_IDS = {
        majorWound: "characterStatusMajorWound",
        unconscious: "characterStatusUnconscious",
        dead: "characterStatusDead",
        temporaryInsanity: "characterStatusTemporaryInsanity",
        permanentInsanity: "characterStatusPermanentInsanity",
        indefiniteInsanity: "characterStatusIndefiniteInsanity"
    };
    const TEST_CHARACTER_SKILL_GROUPS = {
        special: "特殊",
        explore: "探索",
        social: "社交",
        combat: "战斗",
        medical: "医疗",
        move: "运动",
        knowledge: "知识",
        tech: "技术",
        drive: "操纵",
        other: "其他"
    };
    const TEST_CHARACTER_CATEGORY_GROUPS = Object.entries(TEST_CHARACTER_SKILL_GROUPS).reduce((index, [group, category]) => {
        index[category] = group;
        return index;
    }, {});
    const TEST_CHARACTER_BODY_STATUS = {
        majorWound: "重伤",
        unconscious: "昏迷",
        dead: "死亡"
    };
    const TEST_CHARACTER_MENTAL_STATUS = {
        indefiniteInsanity: "不定期疯狂",
        permanentInsanity: "永久疯狂",
        temporaryInsanity: "临时疯狂"
    };
    const SKILL_FILTER_CATEGORIES = ["全部技能", "特殊", "探索", "社交", "战斗", "医疗", "运动", "知识", "技术", "操纵", "其他"];
    const REGIONAL_NAMES = {
        china: {
            family: ["林", "陈", "顾", "沈", "周", "陆", "许", "梁", "赵", "钱", "孙", "李", "王", "吴", "郑", "冯", "蒋", "韩", "杨", "朱", "秦", "何", "吕", "罗", "宋", "谢", "唐", "杜", "程", "苏", "魏", "叶"],
            male: ["雨衡", "明远", "怀瑾", "景行", "子昂", "修文", "亦舟", "远航", "启明", "望舒", "云起", "砚清", "书珩", "临川", "君泽", "予安", "星野", "知白", "立言", "鹤鸣", "清越", "元恺", "文昊", "慕辰", "南烛", "纪行", "守拙", "斯年"],
            female: ["若宁", "清荷", "知遥", "南枝", "书瑶", "映雪", "芷晴", "以沫", "予棠", "云舒", "念真", "采薇", "夕颜", "月白", "景澜", "安歌", "诗涵", "沐晴", "婉仪", "明玥", "洛笙", "令仪", "素问", "清欢", "青黛", "语桐", "初夏", "晚照"],
            neutral: ["安和", "知远", "星河", "沐川", "云深", "青岚", "长风", "一白", "宁川", "砚秋", "归鸿", "明岑", "溪亭", "望川", "逐光", "南星"]
        },
        japan: { family: ["藤原", "佐藤", "高桥", "田中", "渡边", "伊藤"], male: ["悠真", "莲", "翔太", "拓海"], female: ["香里", "美咲", "结衣", "葵"], neutral: ["遥", "光", "律"] },
        korea: { family: ["金", "李", "朴", "崔", "郑", "韩"], male: ["俊浩", "民载", "道允", "志勋"], female: ["素贤", "智雅", "恩彩", "瑞妍"], neutral: ["贤宇", "智安", "夏仁"] },
        western: { family: ["Carter", "Miller", "Bennett", "Morgan", "Reed", "Howard"], male: ["Arthur", "Edward", "Henry", "Victor"], female: ["Eleanor", "Clara", "Grace", "Helen"], neutral: ["Alex", "Robin", "Taylor"], westernOrder: true },
        russia: { family: ["Ivanov", "Petrov", "Sokolov", "Volkov", "Morozov"], male: ["Dmitri", "Nikolai", "Alexei", "Viktor"], female: ["Anastasia", "Irina", "Svetlana", "Katerina"], neutral: ["Sasha", "Valya", "Zhenya"], westernOrder: true },
        india: { family: ["Sharma", "Patel", "Iyer", "Nair", "Kapoor"], male: ["Arjun", "Rahul", "Vikram", "Dev"], female: ["Anika", "Priya", "Meera", "Kavya"], neutral: ["Kiran", "Adi", "Arya"], westernOrder: true },
        france: { family: ["Dubois", "Moreau", "Lefevre", "Laurent", "Bernard"], male: ["Louis", "Henri", "Luc", "Etienne"], female: ["Claire", "Camille", "Elise", "Juliette"], neutral: ["Claude", "Dominique", "Noel"], westernOrder: true },
        germany: { family: ["Muller", "Schmidt", "Weber", "Fischer", "Wagner"], male: ["Karl", "Otto", "Lukas", "Felix"], female: ["Anna", "Greta", "Lena", "Marta"], neutral: ["Alex", "Toni", "Mika"], westernOrder: true },
        spain: { family: ["Garcia", "Lopez", "Martinez", "Sanchez", "Romero"], male: ["Diego", "Mateo", "Javier", "Rafael"], female: ["Lucia", "Sofia", "Isabel", "Carmen"], neutral: ["Cruz", "Angel", "Sol"], westernOrder: true },
        italy: { family: ["Rossi", "Bianchi", "Romano", "Ricci", "Marino"], male: ["Marco", "Luca", "Giovanni", "Matteo"], female: ["Giulia", "Sofia", "Elena", "Bianca"], neutral: ["Andrea", "Noa", "Vale"], westernOrder: true }
    };
    // 职业数据全部来自 /api/character-catalogs/occupations（data/occupations/builtin/*.json）。
    let PRESET_OCCUPATIONS = [];
    /** 职业类别展示顺序（与 data/occupations 的 11 个 slug 对应）。 */
    const OCCUPATION_CATEGORY_ORDER = [
        "literary", "industry", "whiteCollar", "academic", "medical",
        "sports", "service", "religion", "gray", "criminal", "authority"
    ];
    /** 目录未加载时的空职业兜底，避免取值崩溃。 */
    const EMPTY_OCCUPATION = {
        id: "",
        name: "",
        nameKey: "",
        categoryKey: "",
        category: "",
        order: 0,
        creditRating: [0, 99],
        occupationSkills: [],
        pointsFormula: [],
        occupationSkillEntries: [],
        skillBases: {}
    };
    let SKILL_CATALOG = [];
    let SKILL_LOCALE_MAP = {};
    let SKILL_KEY_BY_LABEL = {};
    let BASE_SKILLS = [
        { id: "artCraft", skillKey: "artCraft", name: "技艺", base: 5, value: 5, category: "技术", checked: false },
        { id: "history", skillKey: "history", name: "历史", base: 5, value: 5, category: "知识", checked: false },
        { id: "libraryUse", skillKey: "libraryUse", name: "图书馆使用", base: 20, value: 20, category: "探索", checked: false },
        { id: "naturalWorld", skillKey: "naturalWorld", name: "博物学", base: 10, value: 10, category: "知识", checked: false },
        { id: "occult", skillKey: "occult", name: "神秘学", base: 5, value: 5, category: "知识", checked: false },
        { id: "languageOwn", skillKey: "languageOwn", name: "母语", base: 0, value: 0, category: "社交", checked: false },
        { id: "languageOther", skillKey: "languageOther", name: "外语", base: 1, value: 1, category: "社交", checked: false },
        { id: "psychology", skillKey: "psychology", name: "心理学", base: 10, value: 10, category: "社交", checked: false },
        { id: "creditRating", skillKey: "creditRating", name: "信用评级", base: 0, value: 0, category: "特殊", checked: false },
        { id: "cthulhuMythos", skillKey: "cthulhuMythos", name: "克苏鲁神话", base: 0, value: 0, category: "特殊", checked: false }
    ];
    let cards = [];
    let galleryCards = [];
    let activeCardId = "";
    let activeGallerySearchTerm = "";
    let activeGalleryEditId = "";
    let assignableUsers = [];
    let initialLoad = null;
    let modal = null;
    let nameGeneratorModal = null;
    let occupationTemplateModal = null;
    let weaponPickerModal = null;
    let skillSpecialtyModal = null;
    let skillBaseSettingsModal = null;
    let pendingSkillSpecialtyRowId = "";
    let pendingSkillSpecialtyKey = "";
    let skillBaseSettingsMode = "user";
    let pendingGeneratedName = "";
    let pendingWeaponPickerTarget = "";
    let activeSkillCategoryFilter = "全部技能";
    let editorSkills = [];
    let WEAPON_CATALOG = [];
    let CUSTOM_WEAPONS = [];
    let customWeaponsCardId = "";
    let customWeaponsDirty = false;
    let customWeaponEditingId = "";
    const expandedWeaponCategories = new Set();
    let occupationSkillPointsManuallyEdited = false;
    let personalInterestPointsManuallyEdited = false;
    let combatStatsManuallyEdited = false;
    let characterSaveInFlight = false;
    // 一旦更换规则就只另存，来回切换也不能把自动重算的数值写回原卡。
    let saveProfileCopy = false;
    // AI 草稿已经做过年龄检定，手动调整也不能因切换模式再做一次。
    let ageAdjustmentApplied = false;
    let ageAdjustment = null;
    const characterBatchStates = {
        card: { mode: false, selected: new Set() },
        gallery: { mode: false, selected: new Set() }
    };
    const CHARACTER_BATCH_DOM = {
        card: { toolbar: "characterBatchToolbar", count: "characterBatchCount", selectAll: "characterBatchSelectAll", deleteBtn: "characterBatchDelete", exitBtn: "characterBatchExit", toggle: "characterBatchToggle", listId: "characterList" },
        gallery: { toolbar: "characterGalleryBatchToolbar", count: "characterGalleryBatchCount", selectAll: "characterGalleryBatchSelectAll", deleteBtn: "characterGalleryBatchDelete", exitBtn: "characterGalleryBatchExit", toggle: "characterGalleryBatchToggle", listId: "characterGalleryList" }
    };
    function clampNumber(value, min, max, fallback) {
        const parsed = Number(value);
        if (!Number.isFinite(parsed))
            return fallback;
        return Math.min(max, Math.max(min, Math.round(parsed)));
    }
    function rollDie(sides, random) {
        return Math.floor(random() * sides) + 1;
    }
    function parseAttributeRollFormula(formulaText) {
        const normalized = formulaText.trim().toLowerCase().replace(/\s+/g, "");
        const match = normalized.match(/^\(?(?<dice>\d+)d(?<sides>\d+)(?<bonus>[+-]\d+)?\)?(?:x(?<multiplier>\d+))?$/);
        if (!match?.groups)
            return null;
        const dice = clampNumber(match.groups.dice, 1, 20, 3);
        const sides = clampNumber(match.groups.sides, 2, 100, 6);
        const bonus = clampNumber(match.groups.bonus || 0, -100, 100, 0);
        const multiplier = clampNumber(match.groups.multiplier || 1, 1, 100, 5);
        return { dice, sides, bonus, multiplier };
    }
    function formatAttributeRollFormula(formula) {
        const bonusText = formula.bonus > 0 ? `+${formula.bonus}` : formula.bonus < 0 ? String(formula.bonus) : "";
        const base = `${formula.dice}d${formula.sides}${bonusText}`;
        const wrapped = formula.bonus === 0 ? base : `(${base})`;
        return `${wrapped}x${formula.multiplier}`;
    }
    function rollAttributeFormula(formula, random = Math.random) {
        let total = formula.bonus;
        for (let index = 0; index < formula.dice; index += 1) {
            total += rollDie(formula.sides, random);
        }
        return clampNumber(total * formula.multiplier, 1, 999, 50);
    }
    function normalizeRuleSettings(input) {
        const rawRolls = input?.attributeRolls || DEFAULT_ATTRIBUTE_ROLLS;
        const attributeRolls = ATTRIBUTE_KEYS.reduce((settings, key) => {
            const parsed = parseAttributeRollFormula(rawRolls[key] || DEFAULT_ATTRIBUTE_ROLLS[key]);
            settings[key] = parsed ? formatAttributeRollFormula(parsed) : DEFAULT_ATTRIBUTE_ROLLS[key];
            return settings;
        }, {});
        return {
            attributeRatioPercent: clampNumber(input?.attributeRatioPercent, 1, 100, DEFAULT_RULE_SETTINGS.attributeRatioPercent),
            maxCardsPerUser: clampNumber(input?.maxCardsPerUser, 1, 999, DEFAULT_RULE_SETTINGS.maxCardsPerUser),
            weaponSlotCount: clampNumber(input?.weaponSlotCount, 1, 20, DEFAULT_RULE_SETTINGS.weaponSlotCount),
            allowSkillBaseEdit: Boolean(input?.allowSkillBaseEdit ?? DEFAULT_RULE_SETTINGS.allowSkillBaseEdit),
            attributeRolls
        };
    }
    function getConfigSection(name) {
        const section = global.configManager?.getSection("general", name);
        return section && typeof section === "object" && !Array.isArray(section) ? section : null;
    }
    function loadRuleSettings() {
        const configSection = getConfigSection("character_rules");
        const configRolls = ATTRIBUTE_KEYS.reduce((rolls, key) => {
            const value = configSection?.[`attribute_roll_${key.toLowerCase()}`];
            if (typeof value === "string")
                rolls[key] = value;
            return rolls;
        }, { ...DEFAULT_ATTRIBUTE_ROLLS });
        const storage = safeStorage();
        const localSettings = storage ? parseRuleSettingsFromStorage(storage.getItem(RULE_SETTINGS_STORAGE_KEY)) : null;
        return normalizeRuleSettings({
            attributeRatioPercent: localSettings?.attributeRatioPercent ?? configSection?.attribute_ratio_percent ?? DEFAULT_RULE_SETTINGS.attributeRatioPercent,
            maxCardsPerUser: configSection?.max_cards_per_user ?? localSettings?.maxCardsPerUser ?? DEFAULT_RULE_SETTINGS.maxCardsPerUser,
            weaponSlotCount: configSection?.weapon_slot_count ?? localSettings?.weaponSlotCount ?? DEFAULT_RULE_SETTINGS.weaponSlotCount,
            allowSkillBaseEdit: configSection?.allow_skill_base_edit ?? localSettings?.allowSkillBaseEdit ?? DEFAULT_RULE_SETTINGS.allowSkillBaseEdit,
            attributeRolls: localSettings?.attributeRolls || configRolls
        });
    }
    function parseRuleSettingsFromStorage(raw) {
        if (!raw)
            return null;
        try {
            const parsed = JSON.parse(raw);
            return normalizeRuleSettings(parsed);
        }
        catch {
            return null;
        }
    }
    function persistRuleSettings(settings) {
        const storage = safeStorage();
        if (storage)
            storage.setItem(RULE_SETTINGS_STORAGE_KEY, JSON.stringify(normalizeRuleSettings(settings)));
    }
    const PULP_PRESETS = {
        low: { name: "低通俗", talents: 1, divisor: 10 },
        medium: { name: "中通俗", talents: 2, divisor: 5 },
        high: { name: "高通俗", talents: 4, divisor: 5 }
    };
    // 仅用于辅助填写。每种类型举三个技能例子，不把示例当作完整白名单。
    const PULP_ARCHETYPES = {
        冒险家: { cores: ["DEX", "APP"], examples: "急救、格斗、潜水" },
        猛士: { cores: ["STR"], examples: "斗殴、恐吓、投掷" },
        行乐者: { cores: ["SIZ"], examples: "估价、技艺、取悦" },
        无情斗士: { cores: ["INT"], examples: "乔装、格斗、射击" },
        梦想家: { cores: ["POW"], examples: "技艺、历史、神秘学" },
        极客: { cores: ["INT", "EDU"], examples: "计算机使用、电气维修、科学" },
        探险者: { cores: ["DEX", "POW"], examples: "跳跃、导航、追踪" },
        蛇蝎美人: { cores: ["APP", "INT"], examples: "取悦、乔装、话术" },
        机械师: { cores: ["INT"], examples: "电气维修、机械维修、操作重型机械" },
        反英雄: { cores: ["CON"], examples: "斗殴、侦查、潜行" },
        幕后玩家: { cores: ["APP"], examples: "乔装、话术、说服" },
        老猎人: { cores: ["INT", "CON"], examples: "聆听、博物学、追踪" },
        寻秘者: { cores: ["POW"], examples: "历史、催眠、神秘学" },
        局外人: { cores: ["INT", "CON"], examples: "格斗、急救、医学" },
        叛逆浪人: { cores: ["DEX", "APP"], examples: "法律、锁匠、潜行" },
        学者: { cores: ["EDU"], examples: "历史、图书馆使用、科学" },
        解谜人: { cores: ["INT"], examples: "估价、图书馆使用、侦查" },
        协助者: { cores: ["DEX", "CON"], examples: "急救、导航、摄影" },
        殉道者: { cores: ["CON"], examples: "格斗、急救、说服" },
        侠客: { cores: ["DEX", "APP"], examples: "格斗、跳跃、投掷" },
        寻刺激者: { cores: ["DEX", "POW"], examples: "潜水、汽车驾驶、骑术" },
        硬汉: { cores: ["STR", "SIZ"], examples: "斗殴、射击、恐吓" }
    };
    const PULP_TALENTS = {
        肉体: ["明察秋毫", "快速愈合", "昏暗视觉", "耐力卓绝", "天生神力", "千杯不醉", "强健体魄", "铁骨铮铮", "耳听八方", "魅力四射"],
        精神: ["坚定不移", "百折不挠", "钢铁意志", "一目十行", "语言学家", "魔法亲和", "过目不忘", "博学多才", "灵能觉醒", "足智多谋"],
        战斗: ["处变不惊", "专注打击", "快速装填", "身手敏捷", "目光如炬", "战技卓绝", "疾风连击", "动如脱兔", "快速拔枪", "手枪专精"],
        其他: ["凶神恶煞", "奇妙道具", "吉人天相", "神话知识", "怪奇技术", "遁入暗影", "能工巧匠", "动物朋友", "伪装大师", "早有准备"]
    };
    function normalizePulp(raw) {
        if (!isRecord(raw))
            return;
        const { level, archetype, core, talents } = raw;
        if (level !== "low" && level !== "medium" && level !== "high")
            return;
        const coreKey = ATTRIBUTE_KEYS.find(key => key === core);
        if (!coreKey || coreKey === "LUC")
            return;
        const profile = {
            level, core: coreKey,
            archetype: String(archetype || "").trim(),
            talents: Array.isArray(talents) ? talents.map(item => String(item).trim()).filter(Boolean) : []
        };
        for (const [key, talent] of [["psychic", "灵能觉醒"], ["lore", "博学多才"]]) {
            const spec = raw[key];
            if (profile.talents.includes(talent) && isRecord(spec)) {
                profile[key] = { name: String(spec.name || "").trim(), value: Number(spec.value),
                    pool: spec.pool === "occupation" ? "occupation" : "interest" };
            }
        }
        if (profile.talents.includes("快速装填") && raw.reloadWeapon)
            profile.reloadWeapon = String(raw.reloadWeapon).trim();
        if (profile.talents.includes("动物朋友") && raw.companion)
            profile.companion = String(raw.companion).trim();
        return profile;
    }
    function profileRolls(settings, pulp) {
        const rolls = normalizeRuleSettings(settings).attributeRolls;
        if (pulp) {
            rolls[pulp.core] = "(1d6+13)x5";
            rolls.LUC = "(2d6+6)x5";
        }
        return rolls;
    }
    function randomizeAttributes(random = Math.random, settings = loadRuleSettings(), pulp) {
        const formulas = profileRolls(settings, pulp);
        const roll = (key) => {
            const formula = parseAttributeRollFormula(formulas[key]) || parseAttributeRollFormula(DEFAULT_ATTRIBUTE_ROLLS[key]);
            return formula ? rollAttributeFormula(formula, random) : 50;
        };
        return {
            STR: roll("STR"),
            DEX: roll("DEX"),
            SIZ: roll("SIZ"),
            APP: roll("APP"),
            CON: roll("CON"),
            INT: roll("INT"),
            POW: roll("POW"),
            EDU: roll("EDU"),
            LUC: roll("LUC"),
            AGE: 25
        };
    }
    function calculateMaxHp(attributes, pulp) {
        const divisor = pulp ? PULP_PRESETS[pulp.level].divisor : 10;
        return Math.max(1, Math.floor((attributes.CON + attributes.SIZ) / divisor));
    }
    const MYTHOS_SKILL_KEY = "cthulhuMythos";
    function mythosSkillValue(skills) {
        const mythos = (skills || []).find((skill) => (skill.skillKey || skill.id) === MYTHOS_SKILL_KEY || skill.name === "克苏鲁神话");
        return mythos ? clampNumber(mythos.value, 0, 99, 0) : 0;
    }
    function calculateMaxSan(attributes, mythosValue = 0) {
        // 书口径：初始理智值 = POW，上限 = 99 − 克苏鲁神话值。
        const cap = 99 - clampNumber(mythosValue, 0, 99, 0);
        return clampNumber(cap, 0, 99, 99);
    }
    function calculateMaxMp(attributes) {
        return Math.floor(attributes.POW / 5);
    }
    function calculateHalfAndFifth(value) {
        const normalized = clampNumber(value, 0, 999, 0);
        return {
            half: Math.floor(normalized / 2),
            fifth: Math.floor(normalized / 5)
        };
    }
    function calculateAttributeDisplayValues(value, ratioPercent = loadRuleSettings().attributeRatioPercent) {
        const normalized = clampNumber(value, 0, 999, 0);
        return {
            half: Math.floor(normalized / 2),
            ratio: Math.floor(normalized * clampNumber(ratioPercent, 1, 100, 20) / 100)
        };
    }
    function calculateAttributeBaseTotal(attributes) {
        return ATTRIBUTE_KEYS.reduce((total, key) => total + clampNumber(attributes[key], 0, 99, 0), 0);
    }
    function calculateOccupationSkillPoints(attributes, occupationId) {
        const occupation = getOccupationById(occupationId);
        return occupation.pointsFormula.reduce((total, term) => {
            if (typeof term === "string")
                return total + attributes[term];
            // 「或」项取候选属性中的最高值（房规约定）。
            if (term.choose?.length) {
                const best = term.choose.reduce((max, key) => Math.max(max, attributes[key] ?? 0), 0);
                return total + best * term.multiplier;
            }
            if (!term.attribute)
                return total;
            return total + attributes[term.attribute] * term.multiplier;
        }, 0);
    }
    function calculatePersonalInterestPoints(attributes) {
        return attributes.INT * 2;
    }
    function calculateMov(attributes, pulp) {
        let mov = 8;
        if (attributes.STR < attributes.SIZ && attributes.DEX < attributes.SIZ)
            mov = 7;
        if (attributes.STR > attributes.SIZ && attributes.DEX > attributes.SIZ)
            mov = 9;
        if (pulp)
            return mov;
        if (attributes.AGE >= 40)
            mov -= Math.floor((Math.min(attributes.AGE, 89) - 30) / 10);
        if (attributes.AGE >= 90)
            mov -= 6;
        return Math.max(1, mov);
    }
    function calculateBuildAndDamageBonus(attributes) {
        const total = attributes.STR + attributes.SIZ;
        if (total <= 64)
            return { build: -2, damageBonus: "-2" };
        if (total <= 84)
            return { build: -1, damageBonus: "-1" };
        if (total <= 124)
            return { build: 0, damageBonus: "0" };
        if (total <= 164)
            return { build: 1, damageBonus: "+1D4" };
        if (total <= 204)
            return { build: 2, damageBonus: "+1D6" };
        const extra = Math.floor((total - 205) / 80);
        return { build: 3 + extra, damageBonus: `+${2 + extra}D6` };
    }
    function calculateEquipmentLoad(equipment) {
        return equipment.reduce((summary, item) => ({
            totalWeight: roundMetric(summary.totalWeight + item.weight * item.quantity),
            totalVolume: roundMetric(summary.totalVolume + (item.volume || 0) * item.quantity)
        }), { totalWeight: 0, totalVolume: 0 });
    }
    function roundMetric(value) {
        return Math.round(value * 100) / 100;
    }
    function groupSkillsByCategory(skills) {
        return skills.reduce((summary, skill) => {
            summary[skill.category] = (summary[skill.category] || 0) + 1;
            return summary;
        }, {});
    }
    function countSelectedOccupationSkills(skills) {
        return skills.filter((skill) => skill.checked || skill.occupation).length;
    }
    function getOccupationById(occupationId) {
        return PRESET_OCCUPATIONS.find((occupation) => occupation.id === occupationId) || PRESET_OCCUPATIONS[0] || EMPTY_OCCUPATION;
    }
    function resolveOccupationFromInput(value) {
        const normalized = value.trim();
        if (!normalized)
            return EMPTY_OCCUPATION;
        return PRESET_OCCUPATIONS.find((occupation) => (occupation.id === normalized
            || occupation.name === normalized
            || occupation.nameKey === normalized
            || occupationDisplayName(occupation) === normalized)) || EMPTY_OCCUPATION;
    }
    function resolveOccupationIdFromInput(value) {
        return resolveOccupationFromInput(value).id;
    }
    function resolveOccupationNameFromInput(value) {
        return value.trim() || resolveOccupationFromInput(value).name;
    }
    function getOccupation(card) {
        return getOccupationById(card.occupationId);
    }
    function validateOccupationSkillSelection(card) {
        const occupation = getOccupation(card);
        return {
            selectedOccupationSkills: countSelectedOccupationSkills(card.skills),
            requiredOccupationSkills: occupation.occupationSkills.length,
            creditRatingValid: card.creditRating >= occupation.creditRating[0] && card.creditRating <= occupation.creditRating[1],
            occupationPoints: card.occupationSkillPoints,
            personalInterestPoints: card.personalInterestPoints
        };
    }
    function autoAllocateOccupationSkills(card) {
        const occupation = getOccupation(card);
        const skills = card.skills.map((skill) => {
            const skillKey = resolveSkillKey(skill);
            const occupationSkill = occupation.occupationSkills.includes(skillKey);
            // 职业可指定技能专精：写入专精并按专精重算基础值（保持与专精弹窗一致的低耦合逻辑）。
            const occupationSpecialty = getOccupationSpecialtyKey(occupation, skillKey);
            const specialtyKey = occupationSpecialty || String(skill.specialtyKey || "").trim();
            const base = occupationSpecialty ? resolveEffectiveBase(skillKey, occupationSpecialty, card.attributes, occupation) : skill.base;
            const value = clampNumber(skill.value + (base - skill.base), 0, 99, skill.value);
            const result = {
                ...skill,
                checked: skill.checked || occupationSkill,
                occupation: skill.occupation || occupationSkill,
                base,
                value
            };
            if (specialtyKey)
                result.specialtyKey = specialtyKey;
            else
                delete result.specialtyKey;
            return result;
        });
        return createCharacterCard({ ...card, skills });
    }
    function rollAttributeCheck(attributes, attributeKey, roller = () => Math.floor(Math.random() * 100) + 1) {
        const target = attributes[attributeKey];
        const roll = clampNumber(roller(), 1, 100, 100);
        let level = "失败";
        if (roll === 1)
            level = "大成功";
        else if (roll <= Math.floor(target / 5))
            level = "极难成功";
        else if (roll <= Math.floor(target / 2))
            level = "困难成功";
        else if (roll <= target)
            level = "普通成功";
        else if (roll >= 96)
            level = "大失败";
        return { roll, target, success: roll <= target || roll === 1, level };
    }
    function generateInvestigatorName(gender = "male", random = Math.random) {
        return generateRegionalName("china", gender, random);
    }
    function generateRegionalName(region = "china", gender = "unknown", random = Math.random) {
        const source = REGIONAL_NAMES[region] || REGIONAL_NAMES.china;
        const givenPool = gender === "male" ? source.male : gender === "female" ? source.female : [...source.male, ...source.female, ...source.neutral];
        const family = pickRandom(source.family, random);
        const given = pickRandom(givenPool.length ? givenPool : source.neutral, random);
        return source.westernOrder ? `${given} ${family}` : `${family}${given}`;
    }
    function pickRandom(pool, random) {
        return pool[Math.floor(random() * pool.length)] || pool[0] || "";
    }
    function normalizeAttributes(input) {
        return {
            STR: clampNumber(input?.STR, 1, 99, 50),
            DEX: clampNumber(input?.DEX, 1, 99, 50),
            SIZ: clampNumber(input?.SIZ, 1, 99, 50),
            APP: clampNumber(input?.APP, 1, 99, 50),
            CON: clampNumber(input?.CON, 1, 99, 50),
            INT: clampNumber(input?.INT, 1, 99, 50),
            POW: clampNumber(input?.POW, 1, 99, 50),
            EDU: clampNumber(input?.EDU, 1, 99, 50),
            LUC: clampNumber(input?.LUC ?? input?.LUK, 0, 99, 50),
            AGE: clampNumber(input?.AGE, 15, 99, 25)
        };
    }
    function normalizeNameGender(value) {
        return value === "male" || value === "female" || value === "unknown" ? value : "unknown";
    }
    function createCharacterCard(input = {}) {
        const pulp = normalizePulp(input.pulp);
        const attributes = normalizeAttributes(input.attributes);
        const occupationId = input.occupationId || resolveOccupationIdFromInput(input.occupationName || "");
        const occupation = getOccupationById(occupationId);
        const skills = normalizeSkills(input.skills, attributes, occupation, pulp);
        const maxHp = calculateMaxHp(attributes, pulp);
        const maxSan = calculateMaxSan(attributes, mythosSkillValue(skills));
        const maxMp = calculateMaxMp(attributes);
        const damage = calculateBuildAndDamageBonus(attributes);
        // 初始理智值 = POW；上限受克苏鲁神话值压制（99 − 神话）。
        const initialSan = clampNumber(input.initialSan, 0, maxSan, Math.min(attributes.POW, maxSan));
        const now = new Date().toISOString();
        return {
            ...(pulp ? { pulp } : {}),
            id: input.id || `investigator-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
            ...(input.cardRevision ? { cardRevision: input.cardRevision } : {}),
            public_id: input.public_id || "",
            publisher_id: input.publisher_id ?? null,
            publisher_name: input.publisher_name || "",
            name: input.name || generateInvestigatorName(normalizeNameGender(input.gender)),
            playerId: input.playerId || "",
            era: input.era || "1920s",
            gender: input.gender || "",
            age: attributes.AGE,
            avatar: input.avatar || "",
            occupationId,
            occupationName: input.occupationName || occupation.name,
            creditRating: clampNumber(input.creditRating, 0, 99, 0),
            residence: input.residence || "",
            birthplace: input.birthplace || "",
            attributes,
            maxHp,
            currentHp: clampNumber(input.currentHp, 0, maxHp, maxHp),
            maxSan,
            initialSan,
            currentSan: clampNumber(input.currentSan, 0, maxSan, initialSan),
            magicPoints: clampNumber(input.magicPoints ?? input.currentMp, 0, maxMp, maxMp),
            currentMp: clampNumber(input.currentMp ?? input.magicPoints, 0, maxMp, maxMp),
            maxMp,
            status: pulp ? { ...normalizeStatus(input.status), majorWound: false } : normalizeStatus(input.status),
            occupationSkillPoints: clampNumber(input.occupationSkillPoints, 0, 999, calculateOccupationSkillPoints(attributes, occupationId)),
            personalInterestPoints: clampNumber(input.personalInterestPoints, 0, 999, calculatePersonalInterestPoints(attributes)),
            skillSuccessLimits: normalizeSkillSuccessLimits(input.skillSuccessLimits),
            mov: clampNumber(input.mov, 0, 99, calculateMov(attributes, pulp)),
            build: clampNumber(input.build, -2, 99, damage.build),
            damageBonus: input.damageBonus || damage.damageBonus,
            armor: clampNumber(input.armor, 0, 99, 0),
            skills,
            weapons: normalizeWeapons(input.weapons),
            equipment: normalizeEquipment(input.equipment),
            assets: {
                cash: clampNumber(input.assets?.cash, 0, 999999, 0),
                spendingLevel: clampNumber(input.assets?.spendingLevel, 0, 999999, 0),
                assetsText: input.assets?.assetsText || ""
            },
            background: normalizeBackground(input.background),
            relationships: normalizeRelationships(input.relationships),
            experiencedScenarios: normalizeExperiencedScenarios(input.experiencedScenarios),
            rulesetId: normalizeRulesetId(input.rulesetId),
            createdAt: input.createdAt || now,
            updatedAt: now
        };
    }
    function normalizeSkills(skills, attributes, occupation, pulp) {
        const hasSource = Boolean(skills && skills.length);
        const source = hasSource ? mergeSkillCatalog(skills) : BASE_SKILLS;
        return source.map((skill) => {
            const skillKey = resolveSkillKey(skill);
            const specialtyKey = String(skill.specialtyKey || "").trim();
            // 已存在 / 导入的角色卡以卡片自身存的基础值为准；新建或空技能使用有效基础值。
            // 例外：闪避=敏捷/2、母语=教育是派生基础值，不能信任卡上缓存的旧值（否则 AI 写卡 /
            // 旧目录生成的「闪避 25」会一直留到房间检定里），必须每次按当前属性重算（仍尊重
            // 职业 / 房规 / 用户 / 管理员对这两项技能的覆盖）。
            const dynamicBase = skillKey === "dodge" || skillKey === "languageOwn";
            const base = hasSource && !dynamicBase && Object.prototype.hasOwnProperty.call(skill, "base")
                ? clampNumber(skill.base, 0, 99, resolveEffectiveBase(skillKey, specialtyKey, attributes, occupation))
                : resolveEffectiveBase(skillKey, specialtyKey, attributes, occupation);
            const occupationPoints = clampNumber(skill.occupationPoints, 0, 99, 0);
            const interestPoints = clampNumber(skill.interestPoints, 0, 99, 0);
            const growthPoints = clampNumber(skill.growthPoints, 0, 99, 0);
            const bonusPoints = pulp ? clampNumber(skill.bonusPoints, 0, 99, 0) : 0;
            const total = base + occupationPoints + interestPoints + bonusPoints + growthPoints;
            const value = clampNumber(bonusPoints ? total : skill.value, 0, 99, total);
            const occupationSkill = occupation?.occupationSkills.includes(skillKey) || Boolean(skill.occupation);
            const result = {
                id: skill.id || slugify(skill.name),
                skillKey,
                name: String(skill.name || "未命名技能").slice(0, 40),
                base,
                value,
                category: skill.category || "知识",
                checked: Boolean(skill.checked || occupationSkill),
                occupation: occupationSkill,
                isProfessional: occupationSkill,
                occupationPoints,
                interestPoints,
                ...(bonusPoints ? { bonusPoints } : {}),
                growthPoints
            };
            if (specialtyKey)
                result.specialtyKey = specialtyKey;
            if (isUserDefinedBaseSkill(skillKey))
                result.customBase = true;
            return result;
        });
    }
    function mergeSkillCatalog(skills) {
        const byId = new Map(skills.map((skill) => [skill.id, skill]));
        const byKey = skills.reduce((index, skill) => {
            const skillKey = resolveSkillKey(skill);
            const list = index.get(skillKey) || [];
            list.push(skill);
            index.set(skillKey, list);
            return index;
        }, new Map());
        const merged = BASE_SKILLS.map((base) => {
            const skillKey = resolveSkillKey(base);
            const exact = byId.get(base.id);
            const fallback = byKey.get(skillKey)?.shift();
            return { ...base, ...(exact || fallback || {}) };
        });
        // Keep imported repeatable/custom skills that do not have a matching
        // catalog slot instead of silently dropping their numeric values.
        const consumed = new Set(merged.map((skill) => skill.id));
        for (const skill of skills) {
            if (!consumed.has(skill.id))
                merged.push(skill);
        }
        return merged;
    }
    /** 技能基础值覆盖表键：无专精为 `skillKey`，有专精为 `skillKey.specialtyKey`。 */
    function skillBaseOverrideKey(skillKey, specialtyKey) {
        const specialty = String(specialtyKey || "").trim();
        return specialty ? `${skillKey}.${specialty}` : skillKey;
    }
    function normalizeSkillBaseMap(value) {
        if (typeof value === "string") {
            try {
                return normalizeSkillBaseMap(JSON.parse(value));
            }
            catch {
                return {};
            }
        }
        if (!value || typeof value !== "object" || Array.isArray(value))
            return {};
        return Object.entries(value).reduce((map, [rawKey, rawValue]) => {
            const key = String(rawKey || "").trim();
            if (!key || rawValue === null || rawValue === "")
                return map;
            const parsed = Number(rawValue);
            if (!Number.isFinite(parsed))
                return map;
            map[key] = clampNumber(parsed, 0, 99, 0);
            return map;
        }, {});
    }
    /** 管理员设置中的技能基础值（`general.toml` → `[character_rules].skill_bases`，JSON 字符串）。 */
    function getAdminSkillBases() {
        return normalizeSkillBaseMap(getConfigSection("character_rules")?.skill_bases);
    }
    /** 用户个性化设置的技能基础值（localStorage）。 */
    function getUserSkillBases() {
        const storage = safeStorage();
        return normalizeSkillBaseMap(storage?.getItem(USER_SKILL_BASES_STORAGE_KEY));
    }
    /** 当前房间房规中的技能基础值（进入房间后生效）。 */
    function getRoomSkillBases() {
        const houseRules = global.currentRoom?.house_rules;
        return normalizeSkillBaseMap(houseRules?.skill_bases);
    }
    /** 标记为「用户自填」的技能（如自定义技能）不参与默认值解析。 */
    function isUserDefinedBaseSkill(skillKey) {
        const entry = SKILL_CATALOG.find((item) => item.key === skillKey);
        return Boolean(entry?.userDefinedBase) || skillKey === "custom";
    }
    function getCatalogSkillEntry(skillKey) {
        return SKILL_CATALOG.find((entry) => entry.key === skillKey);
    }
    function getCatalogDefaultBase(skillKey, specialtyKey) {
        const entry = getCatalogSkillEntry(skillKey);
        if (!entry || entry.userDefinedBase)
            return null;
        const specialty = String(specialtyKey || "").trim();
        if (specialty) {
            const match = entry.specialties.find((item) => item.key === specialty);
            if (match && typeof match.base === "number")
                return clampNumber(match.base, 0, 99, entry.base);
        }
        return clampNumber(entry.base, 0, 99, 0);
    }
    /**
     * 有效基础值：房间规则 > 用户个性化 > 管理员设置 > 技能目录默认 > 动态值。
     * 动态值（闪避=DEX/2、母语=EDU）可被上级覆盖；职业文件 skillBases 保持最高优先。
     */
    function resolveEffectiveBase(skillKey, specialtyKey, attributes, occupation) {
        if (isUserDefinedBaseSkill(skillKey))
            return 0;
        const specialty = String(specialtyKey || "").trim();
        const overrideKey = skillBaseOverrideKey(skillKey, specialty);
        if (occupation?.skillBases) {
            if (Object.prototype.hasOwnProperty.call(occupation.skillBases, overrideKey)) {
                return clampNumber(occupation.skillBases[overrideKey], 0, 99, 0);
            }
            if (specialty && Object.prototype.hasOwnProperty.call(occupation.skillBases, skillKey)) {
                return clampNumber(occupation.skillBases[skillKey], 0, 99, 0);
            }
        }
        for (const overrides of [getRoomSkillBases(), getUserSkillBases(), getAdminSkillBases()]) {
            if (Object.prototype.hasOwnProperty.call(overrides, overrideKey))
                return overrides[overrideKey] ?? 0;
            if (specialty && Object.prototype.hasOwnProperty.call(overrides, skillKey))
                return overrides[skillKey] ?? 0;
        }
        if (attributes) {
            if (skillKey === "dodge")
                return Math.floor(attributes.DEX / 2);
            if (skillKey === "languageOwn")
                return clampNumber(attributes.EDU, 0, 99, 0);
        }
        const catalogBase = getCatalogDefaultBase(skillKey, specialty);
        if (catalogBase !== null)
            return catalogBase;
        if (attributes && skillKey === "dodge")
            return Math.floor(attributes.DEX / 2);
        if (attributes && skillKey === "languageOwn")
            return clampNumber(attributes.EDU, 0, 99, 0);
        return 0;
    }
    function resolveSkillKey(skill) {
        return skill.skillKey || skill.id.split("__")[0] || skill.id;
    }
    function getOccupationSpecialtyKey(occupation, skillKey) {
        return (occupation?.occupationSkillEntries || []).filter((entry) => entry.skillKey === skillKey).map((entry) => entry.specialtyKey || "")[0] || "";
    }
    function normalizeWeapons(weapons) {
        return (weapons || []).map((weapon) => {
            const name = String(weapon.name || "").trim();
            if (!name || ["选择武器", "未选择武器", "未命名武器"].includes(name))
                return createEmptyWeapon();
            return {
                name,
                skill: weapon.skill || "",
                skillKey: weapon.skillKey || "",
                specialtyKey: weapon.specialtyKey || "",
                damage: weapon.damage || "",
                range: weapon.range || "",
                impale: typeof weapon.impale === "boolean" ? weapon.impale : null,
                attacks: String(weapon.attacks || ""),
                ammo: String(weapon.ammo || ""),
                malfunction: String(weapon.malfunction || ""),
                weight: String(weapon.weight || ""),
                note: String(weapon.note || "")
            };
        });
    }
    function normalizeEquipment(equipment) {
        return (equipment || []).map((item) => ({
            name: item.name || "未命名装备",
            quantity: clampNumber(item.quantity, 1, 999, 1),
            weight: Math.max(0, Number(item.weight) || 0),
            volume: Math.max(0, Number(item.volume) || 0),
            notes: item.notes || ""
        }));
    }
    function normalizeBackground(background) {
        return {
            appearance: background?.appearance || "",
            ideology: background?.ideology || "",
            significantPeople: background?.significantPeople || "",
            meaningfulLocations: background?.meaningfulLocations || "",
            treasuredPossessions: background?.treasuredPossessions || "",
            traits: background?.traits || "",
            injuriesScars: background?.injuriesScars || "",
            phobiasManias: background?.phobiasManias || "",
            arcaneTomes: background?.arcaneTomes || "",
            spells: background?.spells || "",
            encounters: background?.encounters || "",
            story: background?.story || "",
            education: background?.education || "",
            raceType: background?.raceType || "人类"
        };
    }
    function normalizeStatus(status) {
        return {
            majorWound: Boolean(status?.majorWound),
            unconscious: Boolean(status?.unconscious),
            dead: Boolean(status?.dead),
            temporaryInsanity: Boolean(status?.temporaryInsanity),
            permanentInsanity: Boolean(status?.permanentInsanity),
            indefiniteInsanity: Boolean(status?.indefiniteInsanity)
        };
    }
    function normalizeSkillSuccessLimits(limits) {
        return {
            occupation: clampNumber(limits?.occupation, 0, 99, 75),
            other: clampNumber(limits?.other, 0, 99, 50)
        };
    }
    function normalizeRelationships(relationships) {
        return (relationships || []).map((item) => ({
            name: item.name || "未命名关系",
            description: item.description || "",
            player: item.player || ""
        }));
    }
    function normalizeExperiencedScenarios(scenarios) {
        return (scenarios || []).map((item) => ({
            name: item.name || "",
            experience: item.experience || "",
            ...(item.room_id ? { room_id: item.room_id } : {}),
            ...(item.sanChange || item.san_change ? { sanChange: item.sanChange || item.san_change } : {}),
            ...(item.otherChanges || item.other_changes ? { otherChanges: item.otherChanges || item.other_changes } : {})
        }));
    }
    function slugify(value) {
        return value.toLowerCase().replace(/\s+/g, "-").replace(/[^a-z0-9\-\u4e00-\u9fa5]/g, "");
    }
    function cloneCard(card) {
        return JSON.parse(JSON.stringify(card));
    }
    function safeStorage() {
        try {
            return global.localStorage || null;
        }
        catch {
            return null;
        }
    }
    function currentPlayerId() {
        return String(global.currentUser?.user_id ?? "");
    }
    function isBoundToCurrentPlayer(playerId) {
        if (!playerId)
            return true;
        const user = global.currentUser;
        if (!user)
            return false;
        return playerId === String(user.user_id) || playerId === user.username;
    }
    function isCurrentUserElevated() {
        return ["ADMIN", "OWNER"].includes(global.currentUser?.role || "");
    }
    async function loadAssignableUsers() {
        if (!isCurrentUserElevated()) {
            assignableUsers = [];
            return;
        }
        try {
            const response = await TrpgApi.get("/api/users");
            assignableUsers = response.success && Array.isArray(response.data) ? response.data : [];
            hydratePlayerOptions();
        }
        catch (error) {
            assignableUsers = [];
            console.warn("加载玩家列表失败:", error);
        }
    }
    function hydratePlayerOptions() {
        const list = byId("characterPlayerOptions");
        if (!list)
            return;
        list.innerHTML = assignableUsers
            .filter((user) => user.status !== "banned")
            .map((user) => {
            const id = String(user.id);
            const username = String(user.username || user.id);
            return `<option value="${escapeHtml(username)}" label="${escapeHtml(id)}"></option>`;
        })
            .join("");
    }
    function playerDisplayName(playerId) {
        if (!playerId || playerId === PLAYER_UNBOUND_LABEL)
            return PLAYER_UNBOUND_LABEL;
        const matchedUser = assignableUsers.find((user) => String(user.id) === playerId || user.username === playerId);
        if (matchedUser)
            return matchedUser.username || String(matchedUser.id);
        const currentUser = global.currentUser;
        if (currentUser && (String(currentUser.user_id ?? "") === playerId || currentUser.username === playerId)) {
            return currentUser.username || playerId;
        }
        return playerId;
    }
    function setPlayerBindingInputValue(playerId) {
        setInputValue("characterBoundPlayer", playerDisplayName(playerId));
        const input = byId("characterBoundPlayer");
        if (input) {
            input.readOnly = !isCurrentUserElevated();
            input.placeholder = isCurrentUserElevated() ? "输入玩家 ID，或留空表示未绑定" : "";
        }
        updateUnbindButton(playerId);
    }
    function currentUserCharacterCards() {
        return cards.filter((card) => Boolean(card.playerId) && isBoundToCurrentPlayer(card.playerId));
    }
    function visibleCharacterCards() {
        return isCurrentUserElevated() ? cards : currentUserCharacterCards();
    }
    /** 未登录时目录接口返回 401（职业为空、技能只剩内置兜底），创建/导入必须先登录。 */
    function requireLoginForCharacterAction(action) {
        if (global.currentUser)
            return true;
        showNotification(`请先登录后再${action}`, "warning");
        AuthModule.showAuthModal();
        return false;
    }
    function canCreateCharacterCard() {
        if (isCurrentUserElevated())
            return true;
        const limit = loadRuleSettings().maxCardsPerUser;
        if (currentUserCharacterCards().length < limit)
            return true;
        notify(`普通用户最多只能拥有 ${limit} 张角色卡，请删除旧角色卡或联系管理员调整上限。`, "error");
        return false;
    }
    async function loadOccupationCatalogs() {
        try {
            const response = await TrpgApi.get("/api/character-catalogs/occupations");
            if (response.success && Array.isArray(response.data) && response.data.length) {
                PRESET_OCCUPATIONS = response.data.map(normalizeOccupationCatalog);
                hydrateOccupationSelect();
            }
        }
        catch (error) {
            console.warn("加载职业目录失败:", error);
        }
    }
    function normalizeOccupationCatalog(payload) {
        const entries = payload.occupationSkills || [];
        const skillKeys = Array.from(new Set(entries.flatMap(occupationSkillKeys)));
        const minCredit = clampNumber(payload.creditRating?.min, 0, 99, 9);
        const maxCredit = clampNumber(payload.creditRating?.max, minCredit, 99, 30);
        return {
            id: payload.id || "",
            name: String(payload.name || "").trim() || localizeOccupationName(payload.nameKey, payload.id),
            nameKey: payload.nameKey || "",
            categoryKey: payload.categoryKey || "",
            category: String(payload.category || "").trim(),
            order: Number.isFinite(payload.order) ? Number(payload.order) : 0,
            creditRating: [minCredit, maxCredit],
            occupationSkills: skillKeys,
            pointsFormula: normalizeOccupationFormula(payload.occupationSkillPoints?.terms),
            occupationSkillEntries: entries,
            skillBases: normalizeSkillBases(payload.skillBases)
        };
    }
    function normalizeSkillBases(skillBases) {
        return Object.entries(skillBases || {}).reduce((bases, [skillKey, value]) => {
            const parsed = Number(value);
            if (Number.isFinite(parsed))
                bases[skillKey] = clampNumber(parsed, 0, 99, 0);
            return bases;
        }, {});
    }
    async function loadSkillCatalog() {
        try {
            const response = await TrpgApi.get("/api/character-catalogs/skills");
            if (!response.success || !response.data)
                return;
            const payload = response.data;
            SKILL_CATALOG = normalizeSkillCatalog(payload.skills || []);
            SKILL_LOCALE_MAP = payload.locales?.[payload.defaultLocale || "zh-CN"] || payload.locales?.["zh-CN"] || {};
            SKILL_KEY_BY_LABEL = SKILL_CATALOG.reduce((index, entry) => {
                const sourceLabel = SKILL_LOCALE_MAP[entry.labelKey] || entry.labelKey.split(".").pop() || entry.key;
                const label = localizeCatalogText(sourceLabel);
                index[sourceLabel] = entry.key;
                index[label] = entry.key;
                return index;
            }, {});
            BASE_SKILLS = flattenSkillCatalog(SKILL_CATALOG, SKILL_LOCALE_MAP);
        }
        catch (error) {
            console.warn("加载技能目录失败:", error);
        }
    }
    async function loadWeaponCatalog() {
        try {
            const response = await TrpgApi.get("/api/character-catalogs/weapons");
            WEAPON_CATALOG = response.success && Array.isArray(response.data)
                ? response.data.map(normalizeWeaponCatalog).filter((weapon) => Boolean(weapon.id))
                : [];
        }
        catch (error) {
            WEAPON_CATALOG = [];
            console.warn("加载武器目录失败:", error);
        }
    }
    function normalizeWeaponCatalog(payload) {
        return {
            id: String(payload.id || "").trim(),
            name: String(payload.name || "未命名武器").slice(0, 60),
            category: String(payload.category || "常规").trim() || "常规",
            categoryOrder: Number.isFinite(Number(payload.categoryOrder)) ? Number(payload.categoryOrder) : 10,
            skill: {
                skillKey: String(payload.skill?.skillKey || "").trim(),
                specialtyKey: String(payload.skill?.specialtyKey || "").trim(),
                label: String(payload.skill?.label || "").trim()
            },
            damage: String(payload.damage || "1D3"),
            attacks: String(payload.attacks || "1"),
            impale: Boolean(payload.impale),
            range: String(payload.range || "接触"),
            ammo: String(payload.ammo || "N/A"),
            malfunction: String(payload.malfunction || "N/A"),
            eras: Array.isArray(payload.eras) ? payload.eras.map((era) => String(era)) : [],
            price: String(payload.price || "N/A")
        };
    }
    function normalizeSkillCatalog(entries) {
        return entries.map((entry) => ({
            key: String(entry.key || "").trim(),
            labelKey: String(entry.labelKey || "").trim(),
            category: normalizeSkillCategory(entry.category),
            base: clampNumber(entry.base, 0, 99, 0),
            repeatable: clampNumber(entry.repeatable, 1, 9, 1),
            specialties: Array.isArray(entry.specialties)
                ? entry.specialties.map((specialty) => {
                    const normalized = {
                        key: String(specialty.key || "").trim(),
                        labelKey: String(specialty.labelKey || "").trim()
                    };
                    if (typeof specialty.base === "number")
                        normalized.base = clampNumber(specialty.base, 0, 99, 0);
                    return normalized;
                }).filter((specialty) => Boolean(specialty.key))
                : [],
            eraLimited: Boolean(entry.eraLimited),
            userDefinedBase: Boolean(entry.userDefinedBase)
        })).filter((entry) => Boolean(entry.key));
    }
    function normalizeSkillCategory(value) {
        const allowed = ["特殊", "探索", "社交", "战斗", "医疗", "运动", "知识", "技术", "操纵", "其他"];
        return allowed.includes(value) ? value : "其他";
    }
    function flattenSkillCatalog(entries, locales) {
        const flattened = [];
        entries.forEach((entry) => {
            const label = localizeCatalogText(locales[entry.labelKey] || entry.labelKey.split(".").pop() || entry.key);
            const repeatCount = Math.max(1, entry.repeatable || 1);
            for (let index = 0; index < repeatCount; index += 1) {
                const suffix = repeatCount > 1 ? index + 1 : 0;
                const base = resolveEffectiveBase(entry.key, "", undefined, undefined);
                flattened.push({
                    id: repeatCount > 1 ? `${entry.key}__${suffix}` : entry.key,
                    skillKey: entry.key,
                    name: label,
                    base,
                    value: base,
                    category: entry.category,
                    checked: false
                });
            }
        });
        return flattened.length ? flattened : BASE_SKILLS;
    }
    function normalizeOccupationFormula(terms) {
        const validTerms = [];
        (terms || []).forEach((term) => {
            if (Array.isArray(term.choose) && term.choose.length) {
                const choices = term.choose.filter((key) => ATTRIBUTE_KEYS.includes(key));
                if (!choices.length)
                    return;
                const multiplier = Number(term.multiplier);
                validTerms.push({ choose: choices, multiplier: Number.isFinite(multiplier) ? multiplier : 1 });
                return;
            }
            if (term.attribute === "AGE" || ATTRIBUTE_KEYS.includes(term.attribute)) {
                const multiplier = Number(term.multiplier);
                validTerms.push({ attribute: term.attribute, multiplier: Number.isFinite(multiplier) ? multiplier : 1 });
            }
        });
        return validTerms.length ? validTerms : [{ attribute: "EDU", multiplier: 4 }];
    }
    function occupationSkillKeys(entry) {
        // 仅确定技能参与打勾；「或」「任意 N 项」等模糊条目由 occupationSkillEntries 保留展示。
        return entry.skillKey ? [entry.skillKey] : [];
    }
    function occupationSkillEntryLabel(entry) {
        if (entry.skillKey)
            return formatSkillLabel(entry.skillKey, entry.specialtyKey);
        if (entry.chooseOne)
            return entry.chooseOne.map(occupationSkillEntryLabel).join(localizeCatalogText("或"));
        if (entry.freeChoice)
            return localizeCatalogText(entry.freeChoice);
        return localizeCatalogText("自定义本职技能");
    }
    function formatSkillLabel(skillKey, specialtyKey) {
        const skillName = skillNameById(skillKey);
        if (!specialtyKey)
            return skillName;
        return `${skillName}(${localizeSkillSpecialty(skillKey, specialtyKey)})`;
    }
    function localizeSkillSpecialty(skillKey, specialtyKey) {
        const source = SKILL_LOCALE_MAP[`skillSpecialties.${skillKey}.${specialtyKey}`] || specialtyKey;
        return localizeCatalogText(source);
    }
    function localizeOccupationName(nameKey, fallback) {
        const fallbackText = fallback || nameKey || "未命名职业";
        const source = nameKey ? (window.TrpgI18n?.t(nameKey, fallbackText) || fallbackText) : fallbackText;
        return localizeCatalogText(source);
    }
    function localizeOccupationCategory(categoryKey, fallback) {
        const fallbackText = fallback || "";
        const source = categoryKey ? (window.TrpgI18n?.t(categoryKey, fallbackText) || fallbackText) : fallbackText;
        return source ? localizeCatalogText(source) : "";
    }
    function localizeCatalogText(value) {
        return window.TrpgI18n?.t("", value) || value;
    }
    /**
     * 按规则集 schema 把服务端 payload 归一成前端视图模型。
     * 新卡以 ``sheet`` 为准；旧卡 / 缺字段时用顶层镜像兜底，避免出现空卡。
     */
    function cardInputFromSchema(input) {
        const sheet = input.sheet;
        if (!sheet || typeof sheet !== "object")
            return input;
        const rulesetId = normalizeRulesetId(input.rulesetId);
        if (rulesetId !== RULESET_ID)
            return input;
        const fromSheet = convertTestCharacterJsonToCardInput({
            ...input,
            ...sheet
        });
        return mergeNonEmptyCardInput(input, fromSheet);
    }
    function mergeNonEmptyCardInput(base, preferred) {
        const merged = { ...base };
        for (const [key, value] of Object.entries(preferred)) {
            const empty = value === undefined || value === null || value === ""
                || (Array.isArray(value) && value.length === 0);
            if (!empty || merged[key] === undefined)
                merged[key] = value;
        }
        return merged;
    }
    let cardRead = 0;
    async function loadCards(catalogsReady) {
        const revision = ++cardRead;
        const owner = global.currentUser;
        // Start the same request as the lobby and share it through TrpgApi. Conversion needs the catalogs.
        const valid = () => revision === cardRead && owner === global.currentUser;
        try {
            const [response] = await Promise.all([TrpgApi.get("/api/characters"), catalogsReady]);
            if (!valid()) return;
            cards = [];
            if (response.success && Array.isArray(response.data)) {
                // 其他规则集的卡由统一列表按模块分派，本模块只保留自己的卡，避免重复展示。
                cards = response.data
                    .map((card) => createCharacterCard(cardInputFromSchema(card)))
                    .filter((card) => supportsCard(card));
            }
        }
        catch (error) {
            if (!valid()) return;
            cards = [];
            console.warn("加载角色卡失败：", error);
        }
        const storage = safeStorage();
        if (storage) {
            try {
                const parsed = JSON.parse(storage.getItem(STORAGE_KEY) || "[]");
                if (Array.isArray(parsed) && parsed.length) {
                    const migratedCards = parsed.map((card) => createCharacterCard(card));
                    for (const card of migratedCards) {
                        if (!valid()) return;
                        if (!cards.some((item) => item.id === card.id)) {
                            cards.push(card);
                            await saveCardToServer(card);
                        }
                    }
                    if (!valid()) return;
                    void global.TrpgCharacterListBridge?.refresh?.();
                    storage.removeItem(STORAGE_KEY);
                    storage.removeItem(ACTIVE_STORAGE_KEY);
                }
            }
            catch {
                storage.removeItem(STORAGE_KEY);
            }
        }
        activeCardId = cards[0]?.id || "";
    }
    async function loadCharacterGallery() {
        galleryCards = [];
        try {
            const response = await TrpgApi.get("/api/character-gallery");
            if (response.success && Array.isArray(response.data)) {
                galleryCards = response.data.map((card) => createCharacterCard(cardInputFromSchema(card)));
            }
        }
        catch (error) {
            console.warn("加载角色卡广场失败:", error);
        }
        renderCharacterGallery();
    }
    function renderCharacterGallery() {
        const list = byId("characterGalleryList");
        if (!list)
            return;
        const batch = characterBatchStates.gallery;
        pruneCharacterBatchSelection("gallery");
        if (!galleryCards.length) {
            list.innerHTML = `<div class="character-empty-filter">角色卡广场暂无公开角色卡。</div>`;
            updateCharacterBatchToolbar("gallery");
            return;
        }
        const visibleCards = filteredGalleryCards();
        if (!visibleCards.length) {
            list.innerHTML = `<div class="character-empty-filter">没有符合筛选条件的公开角色卡。</div>`;
            updateCharacterBatchToolbar("gallery");
            return;
        }
        list.innerHTML = visibleCards.map((card) => {
            const selectable = batch.mode && canModifyGalleryCard(card);
            const selected = selectable && batch.selected.has(card.id);
            return `
            <article class="character-card${batch.mode ? " batch-mode" : ""}${selected ? " batch-selected" : ""}" data-gallery-character-id="${escapeHtml(card.id)}"${selectable ? ' data-batch-selectable="true"' : ""}>
                ${selectable ? `<span class="batch-card-check" aria-hidden="true"><i class="fa ${selected ? "fa-check-square-o" : "fa-square-o"}"></i></span>` : ""}
                <div class="character-card-avatar"><img src="${escapeHtml(TrpgAvatar.resolveAvatarSrc(card.name, card.avatar))}" alt=""></div>
                <h5>${escapeHtml(card.name)}</h5>
                <p>${escapeHtml(getOccupation(card).name)} · ${escapeHtml(card.residence || "未知居住地")}</p>
                <p class="character-card-summary">${escapeHtml(card.background.story || card.background.appearance || "暂无角色简介")}</p>
                <div class="character-card-meta">
                    <span>ID ${escapeHtml(card.public_id || card.id)}</span>
                    <span>${escapeHtml(card.publisher_name ? `发布者 ${card.publisher_name}` : "公开角色卡")}</span>
                </div>
                <div class="character-card-actions">
                    ${batch.mode ? "" : `<button type="button" data-gallery-action="preview">预览</button><button type="button" data-gallery-action="apply">应用</button>${canModifyGalleryCard(card) ? `<button type="button" data-gallery-action="edit">编辑</button><button type="button" data-gallery-action="delete">删除</button>` : ""}`}
                </div>
            </article>
        `;
        }).join("");
        updateCharacterBatchToolbar("gallery");
    }
    function filteredGalleryCards() {
        const search = activeGallerySearchTerm.trim().toLowerCase();
        return galleryCards.filter((card) => {
            if (!search)
                return true;
            return [card.name, getOccupation(card).name, card.residence, card.public_id || card.id, card.publisher_name || ""]
                .some((value) => String(value || "").toLowerCase().includes(search));
        });
    }
    function handleGallerySearchInput(event) {
        activeGallerySearchTerm = event.target?.value || "";
        renderCharacterGallery();
    }
    function handleGalleryClick(event) {
        if (characterBatchStates.gallery.mode) {
            const cardElement = event.target.closest("[data-gallery-character-id]");
            const batchId = cardElement?.dataset.galleryCharacterId;
            if (cardElement && batchId && cardElement.dataset.batchSelectable === "true") {
                toggleCharacterBatchSelection("gallery", batchId, cardElement);
            }
            return;
        }
        const button = event.target.closest("[data-gallery-action]");
        if (!button)
            return;
        const card = button.closest("[data-gallery-character-id]");
        const id = card?.dataset.galleryCharacterId;
        if (!id)
            return;
        if (button.dataset.galleryAction === "apply")
            applyGalleryCharacter(id);
        if (button.dataset.galleryAction === "preview")
            previewGalleryCharacter(id);
        if (button.dataset.galleryAction === "edit")
            editGalleryCharacter(id);
        if (button.dataset.galleryAction === "delete")
            void deleteGalleryCharacter(id);
    }
    function canModifyGalleryCard(card) {
        const role = window.currentUser?.role || "USER";
        return role === "ADMIN" || role === "OWNER" || String(card.publisher_id || "") === String(currentPlayerId());
    }
    function previewGalleryCharacter(id) {
        const card = galleryCards.find((item) => item.id === id);
        if (!card)
            return;
        const modalElement = document.createElement("div");
        modalElement.className = "modal fade";
        modalElement.innerHTML = `<div class="modal-dialog modal-xl"><div class="modal-content"><div class="modal-header"><h5 class="modal-title">公开角色卡预览</h5><button type="button" class="btn-close" data-bs-dismiss="modal"></button></div><div class="modal-body">${renderCharacterDetail(card)}</div></div></div>`;
        document.body.appendChild(modalElement);
        const instance = new bootstrap.Modal(modalElement);
        instance.show();
        modalElement.addEventListener("hidden.bs.modal", () => modalElement.remove());
    }
    function editGalleryCharacter(id) {
        const card = galleryCards.find((item) => item.id === id);
        if (card && canModifyGalleryCard(card)) {
            openEditor(card, { galleryId: id });
        }
    }
    async function deleteGalleryCharacter(id) {
        const card = galleryCards.find((item) => item.id === id);
        if (!card || !canModifyGalleryCard(card))
            return;
        const confirmed = await window.TrpgDialog?.confirm({
            title: "删除公开角色卡",
            message: "确定要删除这张公开角色卡吗？",
            confirmText: "删除",
            danger: true,
        });
        if (!confirmed)
            return;
        const response = await TrpgApi.del(`/api/character-gallery/${encodeURIComponent(id)}`);
        if (!response.success) {
            notify(response.error || response.message || "删除公开角色卡失败", "error");
            return;
        }
        galleryCards = galleryCards.filter((item) => item.id !== id);
        renderCharacterGallery();
    }
    function applyGalleryCharacter(galleryCharacterId) {
        const source = galleryCards.find((card) => card.id === galleryCharacterId);
        if (!source || !canCreateCharacterCard())
            return;
        const { public_id: _publicId, cardRevision: _revision, publisher_id: _publisherId, publisher_name: _publisherName, ...sourceCard } = cloneCard(source);
        openEditor(createCharacterCard({
            ...sourceCard,
            id: `gallery-${Date.now()}`,
            playerId: currentPlayerId()
        }));
    }
    function clearCharacterSheetState() {
        ++cardRead;
        cards = [];
        galleryCards = [];
        activeCardId = "";
        activeGallerySearchTerm = "";
        activeGalleryEditId = "";
        characterBatchStates.card.mode = false;
        characterBatchStates.card.selected.clear();
        characterBatchStates.gallery.mode = false;
        characterBatchStates.gallery.selected.clear();
        editorSkills = [];
        pendingGeneratedName = "";
        pendingWeaponPickerTarget = "";
        modal?.hide();
        occupationTemplateModal?.hide();
        weaponPickerModal?.hide();
        render(false);
    }
    async function reloadCharacterSheet() {
        // 登录后重新拉取目录：页面初始化时若尚未登录，目录请求会 401，
        // 只在登录后刷新角色卡列表而不重载目录会导致职业/技能一直为空。
        const catalogs = Promise.all([loadSkillCatalog(), loadOccupationCatalogs()]);
        await Promise.all([loadCards(catalogs), loadAssignableUsers(), global.TrpgCharacterListBridge?.refresh?.()]);
        render(false);
    }
    async function saveCardToServer(card) {
        try {
            const response = await TrpgApi.put(`/api/characters/${encodeURIComponent(card.id)}`, card);
            if (response.success && response.data)
                return createCharacterCard(cardInputFromSchema(response.data));
            notify(response.message || response.error || "保存角色卡失败", "error");
        }
        catch (error) {
            notify(`保存角色卡失败：${characterErrorMessage(error)}`, "error");
        }
        return null;
    }
    async function saveGalleryCardToServer(card) {
        try {
            const publicId = card.public_id || card.id;
            const response = await TrpgApi.put(`/api/character-gallery/${encodeURIComponent(publicId)}`, card);
            if (response.success && response.data)
                return createCharacterCard(cardInputFromSchema(response.data));
            notify(response.message || response.error || "保存广场角色卡失败", "error");
        }
        catch (error) {
            notify(`保存广场角色卡失败：${characterErrorMessage(error)}`, "error");
        }
        return null;
    }
    function byId(id) {
        return typeof document === "undefined" ? null : document.getElementById(id);
    }
    function onCharacterEditorClosed() {
        showPdfReview();
        window.dispatchEvent(new CustomEvent("trpg:character-editor-closed"));
    }
    function initCharacterSheet() {
        if (typeof document === "undefined")
            return;
        const workspace = byId("characterWorkspace");
        if (!workspace || workspace.dataset.initialized === "true")
            return;
        workspace.dataset.initialized = "true";
        const modalElement = byId("characterModal");
        modalElement?.removeEventListener("hidden.bs.modal", onCharacterEditorClosed);
        modalElement?.addEventListener("hidden.bs.modal", onCharacterEditorClosed);
        modal = modalElement && typeof bootstrap !== "undefined" ? new bootstrap.Modal(modalElement) : null;
        const nameModalElement = byId("nameGeneratorModal");
        nameGeneratorModal = nameModalElement && typeof bootstrap !== "undefined" ? new bootstrap.Modal(nameModalElement) : null;
        const occupationModalElement = byId("occupationTemplateModal");
        occupationTemplateModal = occupationModalElement && typeof bootstrap !== "undefined" ? new bootstrap.Modal(occupationModalElement) : null;
        const weaponPickerModalElement = byId("characterWeaponPickerModal");
        weaponPickerModal = weaponPickerModalElement && typeof bootstrap !== "undefined" ? new bootstrap.Modal(weaponPickerModalElement) : null;
        weaponPickerModalElement?.addEventListener("hidden.bs.modal", () => closeCustomWeaponForm());
        const skillSpecialtyModalElement = byId("skillSpecialtyModal");
        skillSpecialtyModal = skillSpecialtyModalElement && typeof bootstrap !== "undefined" ? new bootstrap.Modal(skillSpecialtyModalElement) : null;
        const skillBaseSettingsModalElement = byId("skillBaseSettingsModal");
        skillBaseSettingsModal = skillBaseSettingsModalElement && typeof bootstrap !== "undefined" ? new bootstrap.Modal(skillBaseSettingsModalElement) : null;
        hydrateOccupationSelect();
        bindEvents();
        const catalogsReady = Promise.all([loadSkillCatalog(), loadOccupationCatalogs()]);
        const catalogLoad = Promise.all([
            loadCards(catalogsReady),
            catalogsReady.then(() => {
                hydrateOccupationSelect();
                return loadCharacterGallery();
            })
        ]).then(() => render(false));
        const usersLoad = loadAssignableUsers().then(() => render(false));
        initialLoad = Promise.all([catalogLoad, usersLoad]).then(() => undefined);
    }
    function bindEvents() {
        byId("createCharacter")?.addEventListener("click", () => {
            if (!requireLoginForCharacterAction("创建角色卡"))
                return;
            if (!canCreateCharacterCard())
                return;
            openEditor();
        });
        byId("saveCharacter")?.addEventListener("click", () => {
            void saveFromEditor();
        });
        byId("importCharacter")?.addEventListener("click", () => {
            if (!requireLoginForCharacterAction("导入角色卡"))
                return;
            openCharacterImportDialog();
        });
        // 「导入并发布角色卡」与个人导入共用同一套对话框，只是发布勾选默认打开；
        // 导入成功后走同一条收尾流程（并入列表 + 打开卡面），再发布到广场。
        byId("importGalleryCharacter")?.addEventListener("click", () => {
            if (!requireLoginForCharacterAction("导入角色卡"))
                return;
            if (!canCreateCharacterCard())
                return;
            openCharacterImportDialog({ publish: true });
        });
        byId("importCharacterFile")?.addEventListener("change", importCharacterFiles);
        byId("exportCharacter")?.addEventListener("click", exportActiveCard);
        byId("exportGalleryCharacter")?.addEventListener("click", exportSelectedGalleryCards);
        // 「角色卡广场」按钮此前没有绑定任何事件，点击无反应；这里切到广场标签页。
        byId("openCharacterGallery")?.addEventListener("click", () => {
            window.switchMainTab?.("character-gallery");
        });
        byId("backToCharacterList")?.addEventListener("click", showCharacterList);
        byId("randomizeCharacterName")?.addEventListener("click", openNameGenerator);
        byId("regenerateName")?.addEventListener("click", regenerateNamePreview);
        byId("confirmGeneratedName")?.addEventListener("click", confirmGeneratedName);
        byId("cancelGeneratedName")?.addEventListener("click", () => nameGeneratorModal?.hide());
        byId("nameRegionSelect")?.addEventListener("change", regenerateNamePreview);
        byId("nameGenderSelect")?.addEventListener("change", regenerateNamePreview);
        byId("openOccupationTemplatePicker")?.addEventListener("click", openOccupationTemplatePicker);
        byId("createGalleryCharacter")?.addEventListener("click", () => {
            if (!requireLoginForCharacterAction("创建角色卡"))
                return;
            if (canCreateCharacterCard())
                openEditor();
        });
        byId("characterGallerySearch")?.addEventListener("input", handleGallerySearchInput);
        byId("characterGalleryList")?.addEventListener("click", handleGalleryClick);
        bindCharacterBatchControls("card");
        bindCharacterBatchControls("gallery");
        byId("characterAvatarPreview")?.addEventListener("click", () => byId("characterAvatarUpload")?.click());
        byId("unbindCharacterPlayer")?.addEventListener("click", unbindCharacterPlayerFromEditor);
        const coreSelect = byId("characterPulpCore");
        if (coreSelect) {
            for (const key of ATTRIBUTE_KEYS) {
                if (key !== "LUC")
                    coreSelect.add(new Option(`${ATTRIBUTE_LABELS[key]} · ${key}`, key));
            }
        }
        const types = byId("characterPulpArchetypes");
        for (const [name, profile] of Object.entries(PULP_ARCHETYPES)) {
            types?.append(new Option(profile.cores.join(" / "), name));
        }
        const talents = byId("characterPulpTalentOption");
        for (const [group, options] of Object.entries(PULP_TALENTS)) {
            const section = document.createElement("optgroup");
            section.label = group;
            for (const option of options)
                section.append(new Option(option, option));
            talents?.append(section);
        }
        talents?.addEventListener("change", () => {
            const pulp = readPulp();
            const talent = talents.value;
            talents.value = "";
            if (!pulp || !talent)
                return;
            if (pulp.talents.includes(talent))
                return notify("该天赋已添加。", "warning");
            if (pulp.talents.length >= PULP_PRESETS[pulp.level].talents)
                return notify("当前档位的天赋已满。", "warning");
            setInputValue("characterPulpTalents", [...pulp.talents, talent].join("\n"));
            syncSpecialties();
        });
        byId("characterPulpTalents")?.addEventListener("input", syncSpecialties);
        byId("heroSpecialties")?.addEventListener("input", refreshSkillPointSummary);
        byId("characterPulpLevel")?.addEventListener("change", changePulpLevel);
        byId("characterPulpArchetype")?.addEventListener("input", () => syncArchetypeGuide(true));
        byId("characterPulpCore")?.addEventListener("change", () => syncArchetypeGuide());
        byId("rollPulpAttributes")?.addEventListener("click", () => rollEditorAttributes(true));
        byId("randomizeAttributes")?.addEventListener("click", () => rollEditorAttributes(false));
        byId("saveCharacterRuleSettings")?.addEventListener("click", () => {
            void saveRuleSettingsFromPanel();
        });
        byId("openAdminSkillBaseSettings")?.addEventListener("click", () => openSkillBaseSettings("admin"));
        byId("openUserSkillBaseSettings")?.addEventListener("click", () => openSkillBaseSettings("user"));
        byId("characterOccupation")?.addEventListener("input", () => {
            occupationSkillPointsManuallyEdited = false;
            editorSkills = readChecklistSkills();
            hydrateSkillChecklist(editorSkills);
            refreshEditorRuleSummary();
            renderOccupationHint();
        });
        byId("characterCreditRating")?.addEventListener("input", syncEditorCreditRating);
        byId("characterOccupationSkillPoints")?.addEventListener("input", () => {
            occupationSkillPointsManuallyEdited = true;
            refreshSkillTableCalculations();
        });
        byId("characterPersonalInterestPoints")?.addEventListener("input", () => {
            personalInterestPointsManuallyEdited = true;
            refreshSkillTableCalculations();
        });
        ["characterDamageBonus", "characterBuild", "characterArmor", "characterMov"].forEach((fieldId) => {
            byId(fieldId)?.addEventListener("input", () => {
                combatStatsManuallyEdited = true;
            });
        });
        byId("generateOccupationSkillPoints")?.addEventListener("click", () => {
            occupationSkillPointsManuallyEdited = false;
            setGeneratedOccupationSkillPoints();
            refreshSkillTableCalculations();
        });
        byId("generatePersonalInterestPoints")?.addEventListener("click", () => {
            personalInterestPointsManuallyEdited = false;
            setGeneratedPersonalInterestPoints();
            refreshSkillTableCalculations();
        });
        ["characterOccupationSkillLimit", "characterOtherSkillLimit"].forEach((fieldId) => {
            // 输入过程中只重算派生阈值，避免把尚未输入完整的中间值（如先输入“9”）当作上限写回所有技能
            byId(fieldId)?.addEventListener("input", refreshSkillTableThresholds);
            // 输入完成（失焦/确认）后，再按最终有效上限裁剪各技能点数
            byId(fieldId)?.addEventListener("change", refreshSkillTableCalculations);
        });
        byId("characterSkillCategoryFilters")?.addEventListener("click", handleSkillCategoryFilterClick);
        byId("characterSkillTableBody")?.addEventListener("input", handleSkillTableInput);
        byId("characterSkillTableBody")?.addEventListener("change", handleSkillTableInput);
        byId("characterSkillTableBody")?.addEventListener("click", handleSkillTableClick);
        byId("skillSpecialtyList")?.addEventListener("click", handleSkillSpecialtyListClick);
        byId("cancelSkillSpecialty")?.addEventListener("click", () => skillSpecialtyModal?.hide());
        byId("confirmSkillSpecialty")?.addEventListener("click", confirmSkillSpecialtySelection);
        byId("saveSkillBaseSettings")?.addEventListener("click", () => {
            void saveSkillBaseSettings();
        });
        byId("characterWeaponTableBody")?.addEventListener("input", handleWeaponTableInput);
        byId("characterWeaponTableBody")?.addEventListener("change", handleWeaponTableInput);
        byId("characterWeaponTableBody")?.addEventListener("click", handleWeaponTableClick);
        byId("characterWeaponTableBody")?.addEventListener("keydown", handleWeaponTableKeydown);
        byId("characterWeaponCatalogList")?.addEventListener("click", handleWeaponCatalogClick);
        byId("createCustomWeapon")?.addEventListener("click", createCustomWeaponRow);
        byId("cancelCustomWeapon")?.addEventListener("click", closeCustomWeaponForm);
        byId("saveCustomWeapon")?.addEventListener("click", saveCustomWeaponFromForm);
        byId("removeCurrentWeapon")?.addEventListener("click", removeCurrentWeaponRow);
        byId("addCharacterCompanion")?.addEventListener("click", () => addRelationshipRow());
        byId("characterCompanionList")?.addEventListener("click", handleRelationshipRowClick);
        byId("addCharacterScenario")?.addEventListener("click", () => addExperiencedScenarioRow());
        byId("characterScenarioList")?.addEventListener("click", handleExperiencedScenarioRowClick);
        document.querySelectorAll(".character-attribute-input").forEach((input) => {
            input.addEventListener("input", () => {
                refreshEditorRuleSummary();
            });
        });
        byId("characterAge")?.addEventListener("input", () => {
            resetAgeAdjustment();
            refreshEditorRuleSummary();
        });
        ["characterCurrentHp", "characterCurrentMp", "characterCurrentSan", "characterInitialSan"].forEach((fieldId) => {
            byId(fieldId)?.addEventListener("input", refreshEditorRuleSummary);
        });
        byId("characterAvatarUpload")?.addEventListener("change", handleAvatarUpload);
        bindAgeAdjustmentControls();
        hydrateRuleSettingsPanel();
    }
    function hydrateOccupationSelect() {
        const list = byId("characterOccupationOptions");
        if (!list)
            return;
        list.innerHTML = PRESET_OCCUPATIONS.map((occupation) => `<option value="${escapeHtml(occupationDisplayName(occupation))}"></option>`).join("");
    }
    function hydrateSkillChecklist(skills = BASE_SKILLS) {
        renderSkillTable(skills);
        syncEditorCreditRating();
    }
    function renderSkillTable(skills = BASE_SKILLS) {
        const body = byId("characterSkillTableBody");
        if (!body)
            return;
        const occupation = resolveOccupationFromInput(getInputValue("characterOccupation"));
        const pulp = readPulp();
        const normalized = normalizeSkills(skills, readAttributes(), occupation, pulp);
        const availableCategories = new Set(SKILL_FILTER_CATEGORIES);
        body.innerHTML = normalized.map((skill) => {
            const skillKey = resolveSkillKey(skill);
            const rowId = escapeHtml(skill.id);
            const category = escapeHtml(skill.category || "其他");
            const allowed = availableCategories.has(skill.category || "其他");
            const successLimit = skill.occupation ? getSkillLimit("occupation") : getSkillLimit("other");
            const occupationPoints = skill.occupationPoints || 0;
            const interestPoints = skill.interestPoints || 0;
            const growthPoints = skill.growthPoints || 0;
            const success = clampNumber(skill.base + occupationPoints + interestPoints + (skill.bonusPoints || 0) + growthPoints, 0, skill.bonusPoints ? 99 : successLimit, skill.base);
            const occupationDisabled = skill.occupation ? "" : "disabled";
            const typeButton = buildSkillSpecialtyButton(skill);
            const customNameInput = buildCustomSkillNameInput(skill, rowId);
            const displayName = isCustomSkill(skillKey) ? (skill.name || skillNameById(skillKey)) : skill.name;
            return `
                <tr data-skill-row-id="${rowId}" data-skill-key="${escapeHtml(skillKey)}" data-skill-category="${category}" data-skill-occupation="${skill.occupation ? "1" : "0"}" ${allowed ? "" : 'hidden="hidden"'}>
                    <td><input type="checkbox" class="form-check-input" data-skill-occupation-checkbox="${rowId}" ${skill.occupation ? "checked" : ""}></td>
                    <td>
                        <div class="character-skill-name-cell">
                            <span data-skill-display-name="${rowId}">${escapeHtml(displayName)}</span>
                            ${customNameInput}
                            ${typeButton}
                        </div>
                    </td>
                    <td>${buildSkillBaseCell(skill, rowId)}</td>
                    <td><input type="number" class="form-control form-control-sm character-skill-points-input" min="0" max="${getSkillLimit("occupation")}" value="${occupationPoints}" data-skill-occupation-points="${rowId}" ${occupationDisabled}></td>
                    <td><input type="number" class="form-control form-control-sm character-skill-points-input" min="0" max="${getSkillLimit("other")}" value="${interestPoints}" data-skill-interest-points="${rowId}"></td>
                    ${pulp ? `<td><input type="number" class="form-control form-control-sm character-skill-points-input" min="0" max="99" value="${skill.bonusPoints || 0}" aria-label="${escapeHtml(displayName)}类型奖励" data-skill-bonus-points="${rowId}"></td>` : ""}
                    <td><input type="number" class="form-control form-control-sm character-skill-points-input" min="0" max="${getSkillLimit("other")}" value="${growthPoints}" data-skill-growth-points="${rowId}"></td>
                    <td><span class="character-skill-value-cell" data-skill-success="${rowId}">${success}</span></td>
                    <td><span class="character-skill-value-cell" data-skill-hard="${rowId}">${Math.floor(success / 2)}</span></td>
                    <td><span class="character-skill-value-cell" data-skill-extreme="${rowId}">${Math.floor(success / 5)}</span></td>
                </tr>
            `;
        }).join("");
        refreshSkillTableVisibility();
        refreshSkillPointSummary();
        syncEditorCreditRating();
    }
    /** 自定义技能（用户自填基础值）渲染为可输入控件，其余展示只读基础值。 */
    function buildSkillBaseCell(skill, rowId) {
        const skillKey = resolveSkillKey(skill);
        if (isUserDefinedBaseSkill(skillKey)) {
            return `<input type="number" class="form-control form-control-sm character-skill-points-input" min="0" max="99" value="${skill.base}" data-skill-base="${rowId}">`;
        }
        return `<span class="character-skill-value-cell" data-skill-base="${rowId}">${skill.base}</span>`;
    }
    function buildCustomSkillNameInput(skill, rowId) {
        const skillKey = resolveSkillKey(skill);
        if (!isCustomSkill(skillKey))
            return "";
        const defaultName = skillNameById(skillKey);
        const customName = skill.name && skill.name !== defaultName ? skill.name : "";
        return `<input type="text" class="form-control form-control-sm character-custom-skill-name-input" maxlength="40" value="${escapeHtml(customName)}" placeholder="输入自定义技能" data-custom-skill-name="${rowId}">`;
    }
    function isCustomSkill(skillKey) {
        return skillKey === "custom";
    }
    function buildSkillSpecialtyButton(skill) {
        const skillKey = resolveSkillKey(skill);
        if (!getSkillSpecialties(skillKey).length)
            return "";
        const specialtyKey = String(skill.specialtyKey || "").trim();
        const label = specialtyKey
            ? localizeSkillSpecialty(skillKey, specialtyKey)
            : (window.TrpgI18n?.t("character.skill.specialty.choose", "选择{name}", { name: skill.name }) || `选择${skill.name}`);
        return `<button type="button" class="character-skill-specialty-button" data-skill-specialty-trigger="${escapeHtml(skill.id)}">${escapeHtml(label)}</button>`;
    }
    function getSkillSpecialties(skillKey) {
        return getCatalogSkillEntry(skillKey)?.specialties || [];
    }
    function handleSkillTableClick(event) {
        const trigger = event.target.closest("[data-skill-specialty-trigger]");
        if (!trigger)
            return;
        openSkillSpecialtyPicker(trigger.dataset.skillSpecialtyTrigger || "");
    }
    function openSkillSpecialtyPicker(rowId) {
        const skill = editorSkills.find((item) => item.id === rowId);
        const skillKey = skill ? resolveSkillKey(skill) : (rowId.split("__")[0] || rowId);
        const specialties = getSkillSpecialties(skillKey);
        if (!specialties.length)
            return;
        pendingSkillSpecialtyRowId = rowId;
        pendingSkillSpecialtyKey = String(skill?.specialtyKey || "").trim();
        setInputValue("skillSpecialtyTargetRow", rowId);
        const list = byId("skillSpecialtyList");
        if (list) {
            list.innerHTML = specialties.map((specialty) => {
                const active = specialty.key === pendingSkillSpecialtyKey;
                return `<button type="button" class="character-skill-specialty-option${active ? " is-active" : ""}" data-skill-specialty-option="${escapeHtml(specialty.key)}">${escapeHtml(localizeSkillSpecialty(skillKey, specialty.key))}</button>`;
            }).join("");
        }
        skillSpecialtyModal?.show();
    }
    function handleSkillSpecialtyListClick(event) {
        const option = event.target.closest("[data-skill-specialty-option]");
        if (!option)
            return;
        pendingSkillSpecialtyKey = option.dataset.skillSpecialtyOption || "";
        document.querySelectorAll("#skillSpecialtyList [data-skill-specialty-option]").forEach((item) => {
            item.classList.toggle("is-active", item === option);
        });
    }
    function confirmSkillSpecialtySelection() {
        if (pendingSkillSpecialtyRowId)
            applySkillSpecialty(pendingSkillSpecialtyRowId, pendingSkillSpecialtyKey);
        skillSpecialtyModal?.hide();
    }
    /**
     * 低耦合：把专精写入指定技能行并重算基础值。
     * 专精弹窗与「选择职业」等流程均可直接调用，无需关心行的渲染细节。
     */
    function applySkillSpecialty(rowId, specialtyKey) {
        editorSkills = readChecklistSkills();
        const index = editorSkills.findIndex((item) => item.id === rowId);
        const skill = index < 0 ? undefined : editorSkills[index];
        if (!skill)
            return;
        const skillKey = resolveSkillKey(skill);
        const nextSpecialty = String(specialtyKey || "").trim();
        const base = resolveEffectiveBase(skillKey, nextSpecialty, readAttributes(), resolveOccupationFromInput(getInputValue("characterOccupation")));
        const next = { ...skill, base };
        if (nextSpecialty)
            next.specialtyKey = nextSpecialty;
        else
            delete next.specialtyKey;
        next.value = clampNumber(base + (skill.occupationPoints || 0) + (skill.interestPoints || 0) + (skill.bonusPoints || 0) + (skill.growthPoints || 0), 0, 99, base);
        editorSkills[index] = next;
        hydrateSkillChecklist(editorSkills);
    }
    function formatDefaultBaseLabel(skillKey, value) {
        if (skillKey === "dodge")
            return "DEX/2";
        if (skillKey === "languageOwn")
            return "EDU";
        return value === null ? "—" : String(value);
    }
    function renderSkillBaseSettingsRow(key, label, defaultLabel, overrides, editable) {
        const current = Object.prototype.hasOwnProperty.call(overrides, key) ? String(overrides[key]) : "";
        const control = editable
            ? `<input type="number" class="form-control form-control-sm character-skill-base-input" min="0" max="99" value="${escapeHtml(current)}" placeholder="留空=默认" data-skill-base-key="${escapeHtml(key)}">`
            : `<span class="character-skill-base-readonly">用户自填</span>`;
        return `<tr><td>${escapeHtml(label)}</td><td>${escapeHtml(defaultLabel)}</td><td>${control}</td></tr>`;
    }
    function renderSkillBaseSettingsTable(overrides) {
        const body = byId("skillBaseSettingsTableBody");
        if (!body)
            return;
        const rows = [];
        SKILL_CATALOG.forEach((entry) => {
            const skillName = localizeCatalogText(SKILL_LOCALE_MAP[entry.labelKey] || entry.labelKey.split(".").pop() || entry.key);
            if (entry.userDefinedBase) {
                rows.push(renderSkillBaseSettingsRow(entry.key, skillName, "用户自填", overrides, false));
                return;
            }
            rows.push(renderSkillBaseSettingsRow(entry.key, skillName, formatDefaultBaseLabel(entry.key, getCatalogDefaultBase(entry.key, "")), overrides, true));
            entry.specialties.forEach((specialty) => {
                const label = `${skillName}(${localizeSkillSpecialty(entry.key, specialty.key)})`;
                const key = skillBaseOverrideKey(entry.key, specialty.key);
                rows.push(renderSkillBaseSettingsRow(key, label, formatDefaultBaseLabel(entry.key, getCatalogDefaultBase(entry.key, specialty.key)), overrides, true));
            });
        });
        body.innerHTML = rows.join("");
    }
    function collectSkillBaseOverridesFromModal() {
        const body = byId("skillBaseSettingsTableBody");
        if (!body)
            return {};
        return Array.from(body.querySelectorAll("[data-skill-base-key]")).reduce((map, input) => {
            const key = input.dataset.skillBaseKey || "";
            const raw = input.value.trim();
            if (!key || raw === "")
                return map;
            const parsed = Number(raw);
            if (!Number.isFinite(parsed))
                return map;
            map[key] = clampNumber(parsed, 0, 99, 0);
            return map;
        }, {});
    }
    function skillBaseSettingsHint(mode) {
        if (mode === "admin")
            return "管理员默认值仅作兜底：房间规则与用户个性化未填写时才生效。";
        if (mode === "room")
            return "房间规则优先级最高，进入房间后覆盖用户个性化与管理员默认值。";
        return "用户个性化基础值用于新建角色卡，进入房间后以房规为准。";
    }
    function openSkillBaseSettings(mode) {
        skillBaseSettingsMode = mode;
        setText("skillBaseSettingsMessage", "");
        setText("skillBaseSettingsHint", skillBaseSettingsHint(mode));
        const overrides = mode === "admin" ? getAdminSkillBases() : mode === "room" ? getRoomSkillBases() : getUserSkillBases();
        renderSkillBaseSettingsTable(overrides);
        skillBaseSettingsModal?.show();
    }
    async function saveSkillBaseSettings() {
        const overrides = collectSkillBaseOverridesFromModal();
        setText("skillBaseSettingsMessage", "");
        if (skillBaseSettingsMode === "user") {
            const storage = safeStorage();
            if (storage)
                storage.setItem(USER_SKILL_BASES_STORAGE_KEY, JSON.stringify(overrides));
            await reloadSkillBases();
            setText("skillBaseSettingsMessage", "已保存");
            return;
        }
        if (skillBaseSettingsMode === "admin") {
            const generalConfig = global.configManager?.getConfig("general") || {};
            const characterRules = { ...(getConfigSection("character_rules") || {}), skill_bases: JSON.stringify(overrides) };
            const saved = await global.configManager?.saveConfig("general", { ...generalConfig, character_rules: characterRules });
            await reloadSkillBases();
            setText("skillBaseSettingsMessage", saved === false ? "技能基础值保存失败" : "技能基础值已保存");
            return;
        }
        const roomId = String(global.currentRoom?.id || "");
        if (!roomId) {
            setText("skillBaseSettingsMessage", "尚未进入房间，无法保存房间规则");
            return;
        }
        try {
            const response = await TrpgApi.put(`/api/rooms/${encodeURIComponent(roomId)}/house-rules`, { house_rules: { skill_bases: overrides } });
            if (!response.success) {
                setText("skillBaseSettingsMessage", response.message || "技能基础值保存失败");
                return;
            }
            const room = global.currentRoom;
            if (room)
                room.house_rules = { ...(room.house_rules || {}), skill_bases: response.data?.house_rules?.skill_bases ?? overrides };
            await reloadSkillBases();
            setText("skillBaseSettingsMessage", "技能基础值已保存");
        }
        catch (error) {
            console.error("保存房间技能基础值失败:", error);
            setText("skillBaseSettingsMessage", "技能基础值保存失败，请稍后重试");
        }
    }
    /** 重新加载技能目录并刷新当前编辑中的技能表（房间切换 / 保存基础值后调用）。 */
    async function reloadSkillBases() {
        await loadSkillCatalog();
        if (editorSkills.length)
            hydrateSkillChecklist(editorSkills);
    }
    function getSkillLimit(type) {
        return clampNumber(getInputValue(type === "occupation" ? "characterOccupationSkillLimit" : "characterOtherSkillLimit"), 0, 99, type === "occupation" ? 75 : 50);
    }
    function handleSkillCategoryFilterClick(event) {
        const button = event.target.closest("[data-skill-category]");
        if (!button)
            return;
        activeSkillCategoryFilter = button.dataset.skillCategory || "全部技能";
        document.querySelectorAll("#characterSkillCategoryFilters [data-skill-category]").forEach((item) => {
            item.classList.toggle("is-active", item === button);
        });
        refreshSkillTableVisibility();
    }
    function handleSkillTableInput(event) {
        const row = event.target.closest("tr[data-skill-row-id]");
        if (!row)
            return;
        const target = event.target;
        if (target instanceof HTMLInputElement && target.hasAttribute("data-skill-bonus-points") && target.value !== "") {
            const available = 100 - spentBonusPoints(target);
            const allowed = Math.min(available, 99 - readSkillRowNumber(row, "base", 0)
                - readSkillRowNumber(row, "occupationPoints", 0) - readSkillRowNumber(row, "interestPoints", 0)
                - readSkillRowNumber(row, "growthPoints", 0));
            target.value = String(clampNumber(target.value, 0, Math.max(0, allowed), 0));
        }
        if (target.closest("[data-custom-skill-name]")) {
            syncCustomSkillDisplayName(row);
        }
        refreshSkillTableCalculations();
        // 克苏鲁神话值变化会压低 SAN 上限，立即回收超限的当前 / 初始理智值。
        syncEditorResourceLimits();
        syncEditorCreditRating();
    }
    function hydrateWeaponTable(weapons = []) {
        renderWeaponTable(weapons);
    }
    function renderWeaponTable(weapons = []) {
        const body = byId("characterWeaponTableBody");
        if (!body)
            return;
        const normalized = ensureWeaponSlots(normalizeWeapons(weapons));
        body.innerHTML = normalized.map((weapon, index) => renderWeaponRow(weapon, index)).join("");
        refreshWeaponSuccessRates();
    }
    function getWeaponSlotCount() {
        return loadRuleSettings().weaponSlotCount;
    }
    function ensureWeaponSlots(weapons) {
        const slots = Math.max(getWeaponSlotCount(), weapons.length);
        return Array.from({ length: slots }, (_, index) => weapons[index] || createEmptyWeapon());
    }
    function renderWeaponRow(weapon, index) {
        const rowId = `weapon-${index}`;
        const skillOptions = weaponSkillOptions(weapon);
        const success = findSkillSuccessByWeaponSkill(weapon);
        return `
            <tr data-weapon-row-id="${rowId}">
                <td>
                    <div class="character-weapon-name-field" data-weapon-picker-trigger="${rowId}" role="button" tabindex="0" aria-haspopup="dialog" title="点击选择武器">
                        <input type="text" class="form-control form-control-sm character-weapon-name-input" data-weapon-name="${rowId}" value="${escapeHtml(weapon.name)}" placeholder="点击选择武器" readonly>
                    </div>
                </td>
                <td>
                    <select class="form-select form-select-sm character-weapon-skill-select" data-weapon-skill="${rowId}">
                        ${skillOptions}
                    </select>
                </td>
                <td><span class="character-skill-value-cell" data-weapon-success="${rowId}">${success}</span></td>
                <td><input type="text" class="form-control form-control-sm character-weapon-input" data-weapon-damage="${rowId}" value="${escapeHtml(weapon.damage)}"></td>
                <td><input type="text" class="form-control form-control-sm character-weapon-input" data-weapon-range="${rowId}" value="${escapeHtml(weapon.range)}"></td>
                <td>
                    <select class="form-select form-select-sm character-weapon-impale-select" data-weapon-impale="${rowId}">
                        <option value="" ${weapon.impale === null ? "selected" : ""}>-</option>
                        <option value="false" ${weapon.impale === false ? "selected" : ""}>否</option>
                        <option value="true" ${weapon.impale ? "selected" : ""}>是</option>
                    </select>
                </td>
                <td><input type="text" class="form-control form-control-sm character-weapon-input character-weapon-input-narrow" data-weapon-attacks="${rowId}" value="${escapeHtml(weapon.attacks)}"></td>
                <td><input type="text" class="form-control form-control-sm character-weapon-input character-weapon-input-narrow" data-weapon-ammo="${rowId}" value="${escapeHtml(weapon.ammo)}"></td>
                <td><input type="text" class="form-control form-control-sm character-weapon-input character-weapon-input-narrow" data-weapon-malfunction="${rowId}" value="${escapeHtml(weapon.malfunction)}"></td>
            </tr>
        `;
    }
    function createEmptyWeapon() {
        return {
            name: "",
            skill: "",
            skillKey: "",
            specialtyKey: "",
            damage: "",
            range: "",
            impale: null,
            attacks: "",
            ammo: "",
            malfunction: "",
            weight: "",
            note: ""
        };
    }
    function weaponSkillOptions(selectedWeapon) {
        const options = getWeaponSkillChoices();
        const selectedValue = weaponSkillValue(selectedWeapon);
        return `<option value="">-</option>` + options.map((option) => {
            const selected = option.value === selectedValue || (!selectedValue && option.label === selectedWeapon.skill);
            return `<option value="${escapeHtml(option.value)}" ${selected ? "selected" : ""}>${escapeHtml(option.label)}</option>`;
        }).join("");
    }
    function getWeaponSkillChoices() {
        const choices = [];
        SKILL_CATALOG.forEach((catalog) => {
            if (!isWeaponSkillKey(catalog.key))
                return;
            if (catalog.specialties.length) {
                catalog.specialties.forEach((specialty) => {
                    choices.push({
                        value: `${catalog.key}|${specialty.key}`,
                        label: formatWeaponSkillChoiceLabel(catalog.key, specialty.key),
                        skillKey: catalog.key,
                        specialtyKey: specialty.key
                    });
                });
                return;
            }
            choices.push({
                value: `${catalog.key}|`,
                label: skillNameById(catalog.key),
                skillKey: catalog.key,
                specialtyKey: ""
            });
        });
        const fixed = [
            { value: "throw|", label: skillNameById("throw"), skillKey: "throw", specialtyKey: "" },
            { value: "demolitions|", label: skillNameById("demolitions"), skillKey: "demolitions", specialtyKey: "" },
            { value: "artillery|", label: skillNameById("artillery"), skillKey: "artillery", specialtyKey: "" }
        ];
        return dedupeWeaponSkillChoices([...choices, ...fixed]);
    }
    function isWeaponSkillKey(skillKey) {
        return ["fighting", "firearms", "throw", "demolitions", "artillery", "electricalRepair"].includes(skillKey);
    }
    function dedupeWeaponSkillChoices(choices) {
        const seen = new Set();
        return choices.filter((choice) => {
            if (seen.has(choice.value))
                return false;
            seen.add(choice.value);
            return true;
        });
    }
    function formatWeaponSkillLabel(skill) {
        return formatWeaponSkillChoiceLabel(resolveSkillKey(skill), "");
    }
    function formatWeaponSkillChoiceLabel(skillKey, specialtyKey) {
        const baseName = skillNameById(skillKey);
        const specialtyName = specialtyKey ? localizeSkillSpecialty(skillKey, specialtyKey) : "";
        return specialtyName ? `${baseName}(${specialtyName})` : baseName;
    }
    function weaponSkillValue(weapon) {
        if (weapon.skillKey)
            return `${weapon.skillKey}|${weapon.specialtyKey || ""}`;
        const matched = getWeaponSkillChoices().find((choice) => choice.label === weapon.skill);
        return matched?.value || "";
    }
    function handleWeaponTableInput() {
        refreshWeaponSuccessRates();
    }
    function handleWeaponTableClick(event) {
        const target = event.target;
        const shell = target.closest("[data-weapon-picker-trigger]");
        if (!shell)
            return;
        openWeaponPicker(shell.dataset.weaponPickerTrigger || "");
    }
    function handleWeaponTableKeydown(event) {
        if (event.key !== "Enter" && event.key !== " ")
            return;
        const shell = event.target.closest("[data-weapon-picker-trigger]");
        if (!shell)
            return;
        event.preventDefault();
        openWeaponPicker(shell.dataset.weaponPickerTrigger || "");
    }
    async function openWeaponPicker(rowId) {
        pendingWeaponPickerTarget = rowId;
        setInputValue("weaponPickerTargetRow", rowId);
        const editingId = getInputValue("characterEditingId");
        const owner = global.currentUser;
        await Promise.all([
            loadWeaponCatalog(),
            editingId && !activeGalleryEditId && !saveProfileCopy ? loadCustomWeapons(editingId) : null
        ]);
        if (owner !== global.currentUser || pendingWeaponPickerTarget !== rowId ||
            editingId !== getInputValue("characterEditingId") || !byId("characterModal")?.classList.contains("show")) return;
        renderWeaponCatalog();
        weaponPickerModal?.show();
    }
    async function loadCustomWeapons(characterId) {
        if (!characterId)
            return;
        if (customWeaponsCardId === characterId)
            return;
        customWeaponsCardId = characterId;
        try {
            const response = await TrpgApi.get(`/api/characters/${encodeURIComponent(characterId)}/weapons`);
            CUSTOM_WEAPONS = response.success && response.data?.weapons
                ? response.data.weapons.map(normalizeWeaponCatalog)
                : [];
        }
        catch (error) {
            console.warn("加载自定义武器失败:", error);
            CUSTOM_WEAPONS = [];
        }
    }
    async function persistCustomWeapons(characterId) {
        if (!characterId || activeGalleryEditId)
            return;
        try {
            const response = await TrpgApi.put(`/api/characters/${encodeURIComponent(characterId)}/weapons`, { weapons: CUSTOM_WEAPONS });
            if (response.success && response.data?.weapons) {
                CUSTOM_WEAPONS = response.data.weapons.map(normalizeWeaponCatalog);
                customWeaponsCardId = characterId;
                customWeaponsDirty = false;
            }
        }
        catch (error) {
            console.warn("保存自定义武器失败:", error);
        }
    }
    function weaponCategories() {
        const groups = new Map();
        WEAPON_CATALOG.forEach((weapon) => {
            const name = weapon.category || "常规";
            const order = Number(weapon.categoryOrder) || 10;
            if (!groups.has(name))
                groups.set(name, { name, order, weapons: [] });
            groups.get(name)?.weapons.push(weapon);
        });
        return Array.from(groups.values()).sort((a, b) => a.order - b.order);
    }
    function renderWeaponCatalogCard(weapon, custom = false) {
        return `
            <article class="character-weapon-catalog-card${custom ? " is-custom" : ""}">
                <div class="character-weapon-catalog-head">
                    <strong>${escapeHtml(weapon.name)}</strong>
                    <span class="character-weapon-catalog-skill">【${escapeHtml(formatWeaponCatalogSkillLabel(weapon))}】</span>
                    <button type="button" class="btn btn-sm btn-primary" data-equip-${custom ? "custom-weapon" : "weapon"}="${escapeHtml(weapon.id)}">装备</button>
                </div>
                <div class="character-weapon-catalog-stats">
                    <span>伤害: ${escapeHtml(weapon.damage)}</span>
                    <span>次数: ${escapeHtml(weapon.attacks)}</span>
                    <span>贯穿: ${weapon.impale ? "贯穿" : "非贯穿"}</span>
                    <span>射程: ${escapeHtml(weapon.range)}</span>
                    <span>装弹量: ${escapeHtml(weapon.ammo)}</span>
                    <span>故障率: ${escapeHtml(weapon.malfunction)}</span>
                    <span>年代: ${escapeHtml(weapon.eras.join("、") || "不限")}</span>
                    <span>价格: ${escapeHtml(weapon.price)}</span>
                </div>
                ${custom ? `<div class="character-weapon-catalog-actions">
                    <button type="button" class="btn btn-sm btn-outline-light" data-edit-custom-weapon="${escapeHtml(weapon.id)}">编辑</button>
                    <button type="button" class="btn btn-sm btn-outline-danger" data-delete-custom-weapon="${escapeHtml(weapon.id)}">删除</button>
                </div>` : ""}
            </article>
        `;
    }
    function renderWeaponCategorySection(name, weapons, custom) {
        const expanded = expandedWeaponCategories.has(name);
        const label = custom ? "自定义武器" : name;
        return `
            <section class="character-weapon-category">
                <button type="button" class="character-weapon-category-header${expanded ? " is-open" : ""}" data-toggle-weapon-category="${escapeHtml(name)}" aria-expanded="${expanded}">
                    <span class="character-weapon-category-name">${escapeHtml(label)}</span>
                    <span class="character-weapon-category-count">${weapons.length}</span>
                    <i class="fa fa-chevron-right character-weapon-category-arrow" aria-hidden="true"></i>
                </button>
                <div class="character-weapon-category-grid" ${expanded ? "" : "hidden"}>
                    ${weapons.map((weapon) => renderWeaponCatalogCard(weapon, custom)).join("")}
                </div>
            </section>
        `;
    }
    function renderWeaponCatalog() {
        const container = byId("characterWeaponCatalogList");
        if (!container)
            return;
        const categories = weaponCategories();
        const customSection = CUSTOM_WEAPONS.length
            ? renderWeaponCategorySection("自定义", CUSTOM_WEAPONS, true)
            : "";
        const sections = categories
            .map((category) => renderWeaponCategorySection(category.name, category.weapons, false))
            .join("");
        container.innerHTML = (customSection + sections) || `<div class="background-note">暂无预设武器</div>`;
    }
    function formatWeaponCatalogSkillLabel(weapon) {
        if (weapon.skill.label)
            return weapon.skill.label;
        const baseName = skillNameById(weapon.skill.skillKey || "");
        const specialty = weapon.skill.skillKey && weapon.skill.specialtyKey
            ? localizeSkillSpecialty(weapon.skill.skillKey, weapon.skill.specialtyKey)
            : "";
        return specialty ? `${baseName}(${specialty})` : baseName;
    }
    function handleWeaponCatalogClick(event) {
        const target = event.target;
        const toggle = target.closest("[data-toggle-weapon-category]");
        if (toggle) {
            const name = toggle.dataset.toggleWeaponCategory || "";
            const grid = toggle.nextElementSibling;
            if (!(grid instanceof HTMLElement))
                return;
            const willOpen = grid.hidden;
            grid.hidden = !willOpen;
            toggle.classList.toggle("is-open", willOpen);
            toggle.setAttribute("aria-expanded", String(willOpen));
            if (willOpen) {
                expandedWeaponCategories.add(name);
            }
            else {
                expandedWeaponCategories.delete(name);
            }
            return;
        }
        const equip = target.closest("[data-equip-weapon]");
        if (equip) {
            const preset = WEAPON_CATALOG.find((weapon) => weapon.id === equip.dataset.equipWeapon);
            if (!preset)
                return;
            applyWeaponToRow(presetWeaponToCharacterWeapon(preset));
            weaponPickerModal?.hide();
            return;
        }
        const equipCustom = target.closest("[data-equip-custom-weapon]");
        if (equipCustom) {
            const custom = CUSTOM_WEAPONS.find((weapon) => weapon.id === equipCustom.dataset.equipCustomWeapon);
            if (!custom)
                return;
            applyWeaponToRow(presetWeaponToCharacterWeapon(custom));
            weaponPickerModal?.hide();
            return;
        }
        const editCustom = target.closest("[data-edit-custom-weapon]");
        if (editCustom) {
            const custom = CUSTOM_WEAPONS.find((weapon) => weapon.id === editCustom.dataset.editCustomWeapon);
            if (custom)
                openCustomWeaponForm(custom);
            return;
        }
        const deleteCustom = target.closest("[data-delete-custom-weapon]");
        if (deleteCustom) {
            void deleteCustomWeapon(deleteCustom.dataset.deleteCustomWeapon || "");
        }
    }
    function openCustomWeaponForm(weapon) {
        customWeaponEditingId = weapon?.id || "";
        const skillSelect = byId("customWeaponSkill");
        if (skillSelect) {
            skillSelect.innerHTML = getWeaponSkillChoices().map((choice) => (`<option value="${escapeHtml(choice.value)}">${escapeHtml(choice.label)}</option>`)).join("");
            skillSelect.value = weapon
                ? weaponSkillValue({
                    skillKey: weapon.skill.skillKey || "",
                    specialtyKey: weapon.skill.specialtyKey || "",
                    skill: weapon.skill.label || ""
                })
                : "fighting|brawl";
        }
        setInputValue("customWeaponName", weapon?.name || "");
        setInputValue("customWeaponDamage", weapon?.damage || "");
        setInputValue("customWeaponRange", weapon?.range || "");
        setInputValue("customWeaponImpale", weapon?.impale ? "true" : "false");
        setInputValue("customWeaponAttacks", weapon?.attacks || "");
        setInputValue("customWeaponAmmo", weapon?.ammo || "");
        setInputValue("customWeaponMalfunction", weapon?.malfunction || "");
        setInputValue("customWeaponPrice", weapon?.price || "");
        setInputValue("customWeaponEras", (weapon?.eras || []).join(", "));
        setInputValue("customWeaponNote", "");
        byId("characterWeaponCatalogPane")?.setAttribute("hidden", "");
        byId("characterWeaponCustomForm")?.removeAttribute("hidden");
        byId("customWeaponName")?.focus();
    }
    function closeCustomWeaponForm() {
        customWeaponEditingId = "";
        byId("characterWeaponCustomForm")?.setAttribute("hidden", "");
        byId("characterWeaponCatalogPane")?.removeAttribute("hidden");
    }
    function saveCustomWeaponFromForm() {
        const name = getInputValue("customWeaponName");
        if (!name) {
            notify("请填写武器名称。", "error");
            return;
        }
        const { skillKey, specialtyKey } = parseWeaponSkillSelectValue(getInputValue("customWeaponSkill"));
        const skillSelect = byId("customWeaponSkill");
        const skillLabel = skillSelect?.selectedOptions[0]?.textContent?.trim() || "";
        const eras = getInputValue("customWeaponEras")
            .split(/[,，、]/)
            .map((era) => era.trim())
            .filter(Boolean);
        const weapon = normalizeWeaponCatalog({
            id: customWeaponEditingId || `custom-${Date.now().toString(36)}`,
            name,
            category: "自定义",
            categoryOrder: 999,
            skill: { skillKey, specialtyKey, label: skillLabel },
            damage: getInputValue("customWeaponDamage") || "1D3",
            attacks: getInputValue("customWeaponAttacks") || "1",
            impale: getInputValue("customWeaponImpale") === "true",
            range: getInputValue("customWeaponRange") || "接触",
            ammo: getInputValue("customWeaponAmmo") || "N/A",
            malfunction: getInputValue("customWeaponMalfunction") || "N/A",
            eras,
            price: getInputValue("customWeaponPrice") || "N/A"
        });
        const existingIndex = CUSTOM_WEAPONS.findIndex((item) => item.id === weapon.id);
        if (existingIndex >= 0) {
            CUSTOM_WEAPONS[existingIndex] = weapon;
        }
        else {
            CUSTOM_WEAPONS.push(weapon);
        }
        const row = presetWeaponToCharacterWeapon(weapon);
        row.note = getInputValue("customWeaponNote");
        applyWeaponToRow(row);
        closeCustomWeaponForm();
        weaponPickerModal?.hide();
        customWeaponsDirty = true;
        const editingId = getInputValue("characterEditingId");
        if (editingId && !activeGalleryEditId && !saveProfileCopy) {
            void persistCustomWeapons(editingId);
        }
    }
    async function deleteCustomWeapon(weaponId) {
        if (!weaponId)
            return;
        CUSTOM_WEAPONS = CUSTOM_WEAPONS.filter((weapon) => weapon.id !== weaponId);
        customWeaponsDirty = true;
        renderWeaponCatalog();
        const editingId = getInputValue("characterEditingId");
        if (editingId && !activeGalleryEditId && !saveProfileCopy) {
            await persistCustomWeapons(editingId);
        }
    }
    function presetWeaponToCharacterWeapon(preset) {
        return {
            name: preset.name,
            skill: preset.skill.label || formatWeaponCatalogSkillLabel(preset),
            skillKey: preset.skill.skillKey || "",
            specialtyKey: preset.skill.specialtyKey || "",
            damage: preset.damage,
            range: preset.range,
            impale: preset.impale,
            attacks: preset.attacks,
            ammo: preset.ammo,
            malfunction: preset.malfunction,
            weight: "",
            note: ""
        };
    }
    function applyWeaponToRow(weapon) {
        const row = findWeaponRow(pendingWeaponPickerTarget || getInputValue("weaponPickerTargetRow"));
        if (!row)
            return;
        const rows = readWeaponRows();
        const rowIndex = Array.from(row.parentElement?.children || []).indexOf(row);
        rows[rowIndex] = weapon;
        renderWeaponTable(rows);
    }
    function createCustomWeaponRow() {
        openCustomWeaponForm();
    }
    function removeCurrentWeaponRow() {
        const row = findWeaponRow(pendingWeaponPickerTarget || getInputValue("weaponPickerTargetRow"));
        if (!row)
            return;
        const rows = readWeaponRows();
        const rowIndex = Array.from(row.parentElement?.children || []).indexOf(row);
        rows[rowIndex] = createEmptyWeapon();
        renderWeaponTable(rows);
        weaponPickerModal?.hide();
    }
    function findWeaponRow(rowId) {
        const body = byId("characterWeaponTableBody");
        if (!body || !rowId)
            return null;
        return body.querySelector(`tr[data-weapon-row-id="${CSS.escape(rowId)}"]`);
    }
    function readWeaponRows() {
        const body = byId("characterWeaponTableBody");
        if (!body)
            return [];
        return Array.from(body.querySelectorAll("tr[data-weapon-row-id]")).map((row) => {
            const name = String(row.querySelector("[data-weapon-name]")?.value || "").trim();
            if (!name || ["选择武器", "未选择武器", "未命名武器"].includes(name))
                return createEmptyWeapon();
            const select = row.querySelector("[data-weapon-skill]");
            const selected = parseWeaponSkillSelectValue(select?.value || "");
            return {
                name,
                skill: select?.selectedOptions[0]?.textContent?.trim() || "",
                skillKey: selected.skillKey,
                specialtyKey: selected.specialtyKey,
                damage: readWeaponField(row, "[data-weapon-damage]", ""),
                range: readWeaponField(row, "[data-weapon-range]", ""),
                impale: readWeaponImpale(row),
                attacks: readWeaponField(row, "[data-weapon-attacks]", ""),
                ammo: readWeaponField(row, "[data-weapon-ammo]", ""),
                malfunction: readWeaponField(row, "[data-weapon-malfunction]", ""),
                weight: "",
                note: ""
            };
        });
    }
    function readWeaponImpale(row) {
        const value = row.querySelector("[data-weapon-impale]")?.value;
        if (value === "true")
            return true;
        if (value === "false")
            return false;
        return null;
    }
    function readWeaponField(row, selector, fallback) {
        const value = row.querySelector(selector)?.value.trim();
        return value || fallback;
    }
    function parseWeaponSkillSelectValue(value) {
        const [skillKey, specialtyKey = ""] = value.split("|");
        return { skillKey: skillKey || "", specialtyKey };
    }
    function refreshWeaponSuccessRates() {
        const body = byId("characterWeaponTableBody");
        if (!body)
            return;
        body.querySelectorAll("tr[data-weapon-row-id]").forEach((row) => {
            const rowId = row.dataset.weaponRowId || "";
            const select = row.querySelector("[data-weapon-skill]");
            const selected = parseWeaponSkillSelectValue(select?.value || "");
            const success = findSkillSuccessByWeaponSkill({
                skill: select?.selectedOptions[0]?.textContent?.trim() || "",
                skillKey: selected.skillKey,
                specialtyKey: selected.specialtyKey
            });
            const output = row.querySelector(`[data-weapon-success="${CSS.escape(rowId)}"]`);
            if (output)
                output.textContent = String(success);
        });
    }
    function findSkillSuccessByWeaponSkill(weapon) {
        if (!weapon.skillKey)
            return "";
        const skills = readChecklistSkills();
        const exact = skills.find((skill) => resolveSkillKey(skill) === weapon.skillKey);
        if (exact)
            return exact.value;
        const byLabel = skills.find((skill) => formatWeaponSkillLabel(skill) === weapon.skill || skill.name === weapon.skill);
        if (byLabel)
            return byLabel.value;
        return weapon.skillKey ? weaponSkillBaseFallback(weapon.skillKey) : 0;
    }
    function weaponSkillBaseFallback(skillKey) {
        if (skillKey === "fighting")
            return 1;
        const catalog = SKILL_CATALOG.find((entry) => entry.key === skillKey);
        return catalog ? catalog.base : 0;
    }
    function ageAdjustmentEnabled() {
        const rules = window.currentRoom?.house_rules;
        return Boolean(rules?.coc7_age_adjustments);
    }
    function updateAgeAdjustmentVisibility(isNewCard) {
        const panel = byId("characterAgeAdjustPanel");
        if (!panel)
            return;
        panel.hidden = !(isNewCard && ageAdjustmentEnabled());
        resetAgeAdjustment();
    }
    function resetAgeAdjustment() {
        ageAdjustment = null;
        const body = byId("ageAdjustBody");
        if (body)
            body.hidden = true;
        [
            "ageAdjustStrSizSTR",
            "ageAdjustStrSizSIZ",
            "ageAdjustStrConDexSTR",
            "ageAdjustStrConDexCON",
            "ageAdjustStrConDexDEX"
        ].forEach((id) => setInputValue(id, 0));
        setText("ageAdjustHint", "");
        const log = byId("ageAdjustEduLog");
        if (log)
            log.innerHTML = "";
        const previewButton = byId("previewAgeAdjustment");
        if (previewButton) {
            previewButton.disabled = false;
            previewButton.textContent = "应用年龄调整";
        }
    }
    function ageAdjustmentAllocation(prefix, keys) {
        return keys.reduce((allocation, key) => {
            allocation[key] = Math.max(0, Number(getInputValue(`${prefix}${key}`)) || 0);
            return allocation;
        }, {});
    }
    function ageAdjustmentPoolTotal(allocation) {
        return Object.values(allocation).reduce((total, value) => total + value, 0);
    }
    function renderAgeAdjustmentHint() {
        if (!ageAdjustment) {
            setText("ageAdjustHint", "");
            return;
        }
        const strSizTotal = Math.abs(Math.min(0, ageAdjustment.effects.str_siz_total));
        const strConDexTotal = Math.abs(ageAdjustment.effects.reduction_total);
        const strSizSpent = ageAdjustmentPoolTotal(ageAdjustmentAllocation("ageAdjustStrSiz", ["STR", "SIZ"]));
        const strConDexSpent = ageAdjustmentPoolTotal(ageAdjustmentAllocation("ageAdjustStrConDex", ["STR", "CON", "DEX"]));
        const parts = [];
        if (strSizTotal > 0)
            parts.push(`STR/SIZ 已分配 ${strSizSpent}/${strSizTotal}`);
        if (strConDexTotal > 0)
            parts.push(`STR/CON/DEX 已分配 ${strConDexSpent}/${strConDexTotal}`);
        if (ageAdjustment.eduChecksLeft > 0)
            parts.push(`尚有 ${ageAdjustment.eduChecksLeft} 次 EDU 增强未掷（可留空）`);
        setText("ageAdjustHint", parts.join("；"));
    }
    function renderAgeAdjustment() {
        if (!ageAdjustment)
            return;
        const effects = ageAdjustment.effects;
        const strSizTotal = Math.abs(Math.min(0, effects.str_siz_total));
        const strConDexTotal = Math.abs(effects.reduction_total);
        const signed = (value) => (value > 0 ? `+${value}` : String(value));
        const strSizGroup = byId("ageAdjustStrSizGroup");
        if (strSizGroup)
            strSizGroup.hidden = strSizTotal <= 0;
        setText("ageAdjustStrSizTotal", String(strSizTotal));
        const strConDexGroup = byId("ageAdjustStrConDexGroup");
        if (strConDexGroup)
            strConDexGroup.hidden = strConDexTotal <= 0;
        setText("ageAdjustStrConDexTotal", String(strConDexTotal));
        const eduGroup = byId("ageAdjustEduGroup");
        if (eduGroup)
            eduGroup.hidden = !(effects.edu_checks > 0 || ageAdjustment.eduGain > 0);
        setText("ageAdjustEduRemaining", String(ageAdjustment.eduChecksLeft));
        setText("ageAdjustEduCurrent", String(ageAdjustment.eduCurrent));
        setText("ageAdjustEduGain", String(ageAdjustment.eduGain));
        const rollButton = byId("rollAgeAdjustEdu");
        if (rollButton) {
            rollButton.disabled = ageAdjustment.eduChecksLeft <= 0 || ageAdjustment.eduCurrent >= 99;
            rollButton.textContent = ageAdjustment.eduChecksLeft > 0 ? "掷一次 EDU 增强" : "EDU 增强已掷完";
        }
        const log = byId("ageAdjustEduLog");
        if (log) {
            log.innerHTML = ageAdjustment.eduLog
                .map((line) => `<li>${escapeHtml(line)}</li>`)
                .join("");
        }
        const summaryLines = [
            `年龄段 ${effects.band}：STR/SIZ 合计 ${signed(effects.str_siz_total)}，STR/CON/DEX 合计 ${signed(-effects.reduction_total)}，APP ${signed(effects.app)}。`,
            `MOV ${signed(effects.mov)}（保存时按年龄自动重算，不会二次扣减）；EDU ${signed(effects.edu_points)}，并需进行 ${effects.edu_checks} 次增强检定。`
        ];
        setText("ageAdjustSummary", summaryLines.join("\n"));
        renderAgeAdjustmentHint();
    }
    async function previewAgeAdjustment() {
        if (!ageAdjustmentEnabled())
            return;
        const age = clampNumber(getInputValue("characterAge"), 15, 99, 25);
        try {
            const response = await TrpgApi.post("/api/characters/age-adjustment/preview", { age });
            const effects = response.data;
            if (!effects)
                throw new Error("无法读取年龄调整数据");
            const baseEdu = clampNumber(Number(getInputValue("attributeEDU")), 1, 99, 1);
            ageAdjustment = {
                effects,
                eduGain: 0,
                eduChecksLeft: effects.edu_checks,
                eduCurrent: clampNumber(baseEdu + effects.edu_points, 1, 99, 1),
                eduLog: []
            };
            const body = byId("ageAdjustBody");
            if (body)
                body.hidden = false;
            renderAgeAdjustment();
        }
        catch (error) {
            notify(error instanceof Error ? error.message : "年龄调整预览失败", "error");
        }
    }
    async function rollAgeAdjustmentEdu() {
        if (!ageAdjustment || ageAdjustment.eduChecksLeft <= 0)
            return;
        const rollButton = byId("rollAgeAdjustEdu");
        if (rollButton)
            rollButton.disabled = true;
        try {
            const response = await TrpgApi.post("/api/characters/age-adjustment/edu-roll", { edu: ageAdjustment.eduCurrent });
            const step = response.data;
            if (!step)
                throw new Error("无法读取 EDU 增强结果");
            ageAdjustment.eduChecksLeft -= 1;
            ageAdjustment.eduGain += step.gain;
            ageAdjustment.eduCurrent = step.to;
            const attempt = ageAdjustment.effects.edu_checks - ageAdjustment.eduChecksLeft;
            ageAdjustment.eduLog.push(`第 ${attempt} 次：掷出 ${step.roll ?? "-"}，EDU ${step.from} → ${step.to}` +
                (step.gain > 0 ? `（+${step.gain}）` : "（未提升）"));
            renderAgeAdjustment();
        }
        catch (error) {
            notify(error instanceof Error ? error.message : "EDU 增强检定失败", "error");
        }
        finally {
            if (rollButton)
                rollButton.disabled = !ageAdjustment || ageAdjustment.eduChecksLeft <= 0 || ageAdjustment.eduCurrent >= 99;
        }
    }
    async function confirmAgeAdjustment() {
        if (!ageAdjustment)
            return;
        const effects = ageAdjustment.effects;
        const strSizTotal = Math.abs(Math.min(0, effects.str_siz_total));
        const strConDexTotal = Math.abs(effects.reduction_total);
        const strSizAllocation = ageAdjustmentAllocation("ageAdjustStrSiz", ["STR", "SIZ"]);
        const strConDexAllocation = ageAdjustmentAllocation("ageAdjustStrConDex", ["STR", "CON", "DEX"]);
        if (ageAdjustmentPoolTotal(strSizAllocation) !== strSizTotal) {
            setText("ageAdjustHint", `STR/SIZ 需要恰好分配 ${strSizTotal} 点`);
            return;
        }
        if (ageAdjustmentPoolTotal(strConDexAllocation) !== strConDexTotal) {
            setText("ageAdjustHint", `STR/CON/DEX 需要恰好分配 ${strConDexTotal} 点`);
            return;
        }
        const confirmButton = byId("confirmAgeAdjustment");
        if (confirmButton)
            confirmButton.disabled = true;
        try {
            const response = await TrpgApi.post("/api/characters/age-adjustment/apply", {
                age: effects.age,
                str_siz_allocation: strSizAllocation,
                str_con_dex_allocation: strConDexAllocation,
                edu_gain: ageAdjustment.eduGain
            });
            const deltas = response.data?.deltas;
            if (!deltas)
                throw new Error("无法读取年龄调整结果");
            const current = readAttributes();
            const next = { ...current };
            ["STR", "SIZ", "CON", "DEX", "APP", "EDU"].forEach((key) => {
                next[key] = clampNumber(current[key] + Number(deltas[key] || 0), 1, 99, current[key]);
            });
            ATTRIBUTE_KEYS.forEach((key) => setInputValue(`attribute${key}`, next[key]));
            refreshEditorRuleSummary();
            // 年龄调整直接改写属性，必须强制重算 HP / 伤害加成 / MOV 等派生值。
            syncEditorCombatStats(next, true);
            ageAdjustment = null;
            ageAdjustmentApplied = true;
            ageAdjustAdjustmentAppliedUi();
            notify("年龄调整已写入属性，请检查后保存角色卡", "success");
        }
        catch (error) {
            notify(error instanceof Error ? error.message : "年龄调整应用失败", "error");
        }
        finally {
            if (confirmButton)
                confirmButton.disabled = false;
        }
    }
    function ageAdjustAdjustmentAppliedUi() {
        const body = byId("ageAdjustBody");
        if (body)
            body.hidden = true;
        const previewButton = byId("previewAgeAdjustment");
        if (previewButton) {
            previewButton.disabled = true;
            previewButton.textContent = "年龄调整已应用";
        }
        setText("ageAdjustHint", "");
    }
    function bindAgeAdjustmentControls() {
        byId("previewAgeAdjustment")?.addEventListener("click", () => {
            void previewAgeAdjustment();
        });
        byId("rollAgeAdjustEdu")?.addEventListener("click", () => {
            void rollAgeAdjustmentEdu();
        });
        byId("confirmAgeAdjustment")?.addEventListener("click", () => {
            void confirmAgeAdjustment();
        });
        byId("cancelAgeAdjustment")?.addEventListener("click", () => {
            resetAgeAdjustment();
        });
        [
            "ageAdjustStrSizSTR",
            "ageAdjustStrSizSIZ",
            "ageAdjustStrConDexSTR",
            "ageAdjustStrConDexCON",
            "ageAdjustStrConDexDEX"
        ].forEach((id) => byId(id)?.addEventListener("input", renderAgeAdjustmentHint));
    }
    /**
     * 卡面归属守卫：本模块只接管 coc7 卡。
     * 遇到其他规则集的卡直接拒绝并给出原因，不渲染半成品只读界面——
     * 否则用户会以为卡还可用，实际既改不了也存不回去。
     */
    function supportsCard(card) {
        return normalizeRulesetId(card?.rulesetId) === RULESET_ID;
    }
    function foreignCardMessage(card) {
        const id = normalizeRulesetId(card?.rulesetId);
        return `该角色卡属于规则集「${id}」，当前客户端未加载对应卡面实现，已阻止打开以免误改数据。`;
    }
    // Only catalog fields and editable narrative data may come from the model.
    // Identity, dice, derived statistics and point ceilings stay under editor control.
    function buildIdeaDraft(raw, attributes, occupation) {
        const card = createCharacterCard({
            attributes, occupationId: occupation.id, occupationName: occupation.name,
            name: raw.name || "", gender: raw.gender === "female" ? "女" : raw.gender === "male" ? "男" : raw.gender || "",
            era: raw.era || "", playerId: currentPlayerId(),
            birthplace: raw.birthplace || "", residence: raw.residence || "",
            ...(raw.background && { background: raw.background }), ...(raw.assets && { assets: raw.assets }),
            equipment: Array.isArray(raw.equipment) ? raw.equipment : [],
            relationships: Array.isArray(raw.relationships) ? raw.relationships : [],
            weapons: Array.isArray(raw.weapons) ? raw.weapons : []
        });
        const suggestions = Array.isArray(raw.skills) ? raw.skills.filter(Boolean) : [];
        const used = new Set();
        const weights = new Map();
        const jobs = new Set(occupation.occupationSkills);
        const rank = (key) => {
            const entry = suggestions.find(x => x.skillKey === key);
            return clampNumber(entry?.occupationPoints, 0, 99, 0) + (entry?.occupation ? 1 : 0);
        };
        let choices = 0;
        for (const entry of occupation.occupationSkillEntries || []) {
            const keys = (entry.chooseOne || []).map(x => x.skillKey || "").filter(x => x && !jobs.has(x));
            const preferred = keys.sort((a, b) => rank(b) - rank(a))[0];
            if (preferred)
                jobs.add(preferred);
            const count = /^任意([一两二三四])/.exec(entry.freeChoice || "")?.[1];
            if (count)
                choices += "一两三四".indexOf(count === "二" ? "两" : count) + 1;
        }
        const optional = suggestions.map(x => x.skillKey || "").filter(key => key && key !== "creditRating" && key !== MYTHOS_SKILL_KEY && rank(key) > 0 &&
            !jobs.has(key) && card.skills.some(s => resolveSkillKey(s) === key));
        for (const key of Array.from(new Set(optional)).sort((a, b) => rank(b) - rank(a)).slice(0, choices))
            jobs.add(key);
        const credit = card.skills.find(s => s.skillKey === "creditRating");
        const [low, high] = occupation.creditRating;
        card.creditRating = clampNumber(raw.creditRating, low, Math.min(75, high), low);
        for (const s of card.skills) {
            const key = resolveSkillKey(s);
            if (used.has(key) || key === MYTHOS_SKILL_KEY || key === "custom")
                continue;
            used.add(key);
            const idea = suggestions.find(x => x.skillKey === key || x.name === s.name);
            const professional = s === credit || jobs.has(key);
            s.occupation = s.checked = s.isProfessional = professional;
            const specialty = getOccupationSpecialtyKey(occupation, key) || getSkillSpecialties(key).find(x => x.key === idea?.specialtyKey || localizeSkillSpecialty(key, x.key) === idea?.specialtyKey)?.key;
            if (specialty) {
                s.specialtyKey = specialty;
                s.base = resolveEffectiveBase(key, specialty, attributes, occupation);
            }
            s.occupationPoints = s === credit ? Math.max(0, card.creditRating - s.base) : 0;
            s.interestPoints = s.growthPoints = 0;
            s.value = s.base + s.occupationPoints;
            if (s !== credit)
                weights.set(s, [
                    professional ? clampNumber(idea?.occupationPoints, 1, 75, 10) : 0,
                    clampNumber(idea?.interestPoints, 0, 50, 0)
                ]);
        }
        // Weighted allocation respects both the actual roll and the remaining space on each skill.
        function allocate(count, field, index) {
            while (count-- > 0) {
                let best;
                let score = 0;
                weights.forEach((w, skill) => {
                    if (skill.value >= (skill.occupation ? 75 : 50) || (skill[field] || 0) >= 50 && index === 1)
                        return;
                    const priority = w[index] / (1 + (skill[field] || 0));
                    if (priority > score) {
                        best = skill;
                        score = priority;
                    }
                });
                if (!best)
                    break;
                best[field] = (best[field] || 0) + 1;
                best.value++;
            }
        }
        allocate(card.occupationSkillPoints - (credit?.occupationPoints || 0), "occupationPoints", 0);
        allocate(card.personalInterestPoints, "interestPoints", 1);
        return card;
    }
    async function openIdeaGenerator() {
        if (!requireLoginForCharacterAction("AI 车卡") || byId("ideaDialog"))
            return;
        const owner = currentPlayerId();
        const dialog = document.createElement("dialog");
        dialog.id = "ideaDialog";
        dialog.setAttribute("aria-labelledby", "ideaTitle");
        dialog.innerHTML = `
          <style>
            #ideaDialog{width:min(610px,95vw);max-height:90dvh;border:1px solid #81918f66;border-radius:18px;padding:0;background:var(--bs-body-bg,#fff);color:var(--bs-body-color,#263636);box-shadow:0 18px 70px #0004}
            #ideaDialog::backdrop{background:#0a1925aa;backdrop-filter:blur(9px)}
            #ideaDialog form{padding:clamp(16px,4vw,28px);display:grid;gap:14px}
            #ideaDialog fieldset{display:grid;gap:12px;min-width:0}
            #ideaDialog .pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
            #ideaDialog label{display:grid;gap:5px;font-size:14px;min-width:0}
            #ideaDialog .line{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
            #ideaDialog output{display:block;white-space:pre-line;overflow-wrap:anywhere;font-size:14px;line-height:1.7}
            #ideaDialog .dice{background:#4b9b9417;border-radius:10px;padding:12px;font-size:14px}
            #ideaDialog .rolls{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:8px;font-variant-numeric:tabular-nums}
            #ideaDialog button{border-radius:9px}
            #ideaDialog .btn-close{background:none;color:inherit;opacity:1;font-size:22px;line-height:1;padding:4px}
          </style>
          <form>
            <div class="line"><h5 id="ideaTitle" class="m-0">CoC 7 版 AI 车卡</h5><button type="button" class="btn-close" aria-label="关闭">×</button></div>
            <fieldset>
              <label>你想扮演谁？<textarea id="ideaText" rows="3" class="form-control" maxlength="1200" placeholder="例如，一位怕水的女记者，为了寻找失踪的姐姐，第一次登上远洋客轮。擅长摄影，不带枪。" autofocus></textarea></label>
              <div class="pair">
                <label>姓名<input id="ideaName" class="form-control" maxlength="60" placeholder="按设定生成"></label>
                <label>时代<input id="ideaEra" class="form-control" maxlength="40" placeholder="如 1920s、现代"></label>
                <label>职业<select id="ideaJob" class="form-select"><option value="">按想法匹配</option></select></label>
                <label>年龄（20–59 岁）<input id="ideaAge" class="form-control" type="number" min="20" max="59" placeholder="按设定生成"></label>
              </div>
              <label>参考剧本（可选）<select id="ideaScenario" class="form-select"><option value="">不关联剧本</option></select></label>
              <div class="dice"><div class="line"><b>基础属性</b><button type="button" class="btn btn-sm btn-outline-secondary" id="ideaRoll">重新掷骰</button></div><div class="rolls"></div></div>
            </fieldset>
            <small>指定的字段优先。AI 补全其余内容，年龄修正后可在编辑器里调整。保存前不会写入角色库。</small>
            <output aria-live="polite"></output>
            <div class="line"><button type="submit" class="btn btn-primary" id="ideaGenerate">生成草稿</button><button type="button" class="btn btn-success" id="ideaUse" hidden>进入编辑器</button></div>
          </form>`;
        document.body.append(dialog);
        const form = dialog.querySelector("form");
        const fields = dialog.querySelector("fieldset");
        const out = dialog.querySelector("output");
        const send = byId("ideaGenerate");
        const use = byId("ideaUse");
        const job = byId("ideaJob");
        const scenario = byId("ideaScenario");
        const controller = new AbortController();
        const close = () => dialog.close();
        global.addEventListener("trpg:user-changed", close);
        dialog.onclose = () => {
            controller.abort();
            global.removeEventListener("trpg:user-changed", close);
            dialog.remove();
        };
        dialog.querySelector(".btn-close").addEventListener("click", close);
        dialog.showModal();
        let draft;
        let base = randomizeAttributes();
        const reset = () => {
            draft = undefined;
            use.hidden = true;
            send.textContent = "生成草稿";
            out.textContent = "";
        };
        fields.oninput = reset;
        const paint = () => {
            reset();
            const labels = { STR: "力量", DEX: "敏捷", SIZ: "体型", APP: "外貌", CON: "体质", INT: "智力", POW: "意志", EDU: "教育", LUC: "幸运" };
            dialog.querySelector(".rolls").replaceChildren(...Object.entries(labels).map(([k, label]) => {
                const span = document.createElement("span");
                span.textContent = label + "  " + base[k];
                return span;
            }));
        };
        paint();
        byId("ideaRoll").onclick = () => { base = randomizeAttributes(); paint(); };
        send.disabled = true;
        void TrpgApi.get("/api/scenarios").then(res => {
            for (const item of res?.data || [])
                if (!item.ruleset_id || item.ruleset_id === "coc7")
                    scenario.add(new Option(item.title, String(item.id)));
        }).catch(() => { scenario.options[0].text = "剧本暂不可用，可直接生成"; });
        await initialLoad?.catch(() => undefined);
        if (!dialog.open)
            return;
        if (!canCreateCharacterCard()) {
            close();
            return;
        }
        for (const item of PRESET_OCCUPATIONS)
            if (item.id)
                job.add(new Option(item.name, item.id));
        if (!job.options[1]) {
            out.textContent = "职业目录加载失败，请刷新重试。";
            return;
        }
        send.disabled = false;
        use.onclick = () => {
            if (!draft || owner !== currentPlayerId() || !canCreateCharacterCard())
                return;
            close();
            openEditor(undefined, { ideaDraft: draft });
        };
        let adjusted;
        let rolledBase;
        let log = "";
        form.onsubmit = async (event) => {
            event.preventDefault();
            if (send.disabled)
                return;
            const value = (key) => getInputValue("idea" + key).trim();
            const name = value("Name"), era = value("Era"), age = Number(value("Age"));
            const description = [value("Text"), name && "指定姓名 " + name, era && "指定时代 " + era,
                age && "指定年龄 " + age, job.value && "指定职业 " + job.selectedOptions[0].text,
                "年龄范围20至59岁。职业使用目录中的准确 ID。按以下掷骰属性设计人物，避免剧透。技能用目录 skillKey，专长填写 specialtyKey，至少给五项兴趣技能加点。",
                JSON.stringify({ ...base, AGE: age || undefined })].filter(Boolean).join("。");
            fields.disabled = send.disabled = use.disabled = true;
            use.hidden = true;
            out.textContent = "正在生成调查员，请稍候…";
            try {
                const result = await TrpgApi.post("/api/characters/generate", { description, scenario_id: scenario.value || null }, { signal: controller.signal });
                if (!dialog.open || owner !== currentPlayerId())
                    return;
                const raw = result?.data?.character;
                if (!result?.success || !raw)
                    throw new Error(result?.message || result?.error || "未收到人物卡");
                const occupation = resolveOccupationFromInput(job.value || String(raw.occupationId || ""));
                const chosen = occupation.id ? occupation : resolveOccupationFromInput(String(raw.occupationName || ""));
                if (!chosen.id)
                    throw new Error("AI 未匹配到职业，请从职业栏选一项再生成。");
                const years = age || clampNumber(raw.age || raw.attributes?.AGE, 20, 59, 25);
                if (!adjusted || adjusted.AGE !== years || rolledBase !== base) {
                    const a = { ...base, AGE: years };
                    const steps = [];
                    const loss = years >= 50 ? 10 : years >= 40 ? 5 : 0;
                    if (loss) {
                        const keys = ["STR", "CON", "DEX"];
                        const k = keys.reduce((x, y) => a[x] >= a[y] ? x : y);
                        a[k] = Math.max(1, a[k] - loss);
                        a.APP = Math.max(1, a.APP - loss);
                        steps.push(k + " 和 APP 各减 " + loss);
                    }
                    for (let i = 0; i <= loss / 5; i++) {
                        const step = await TrpgApi.post("/api/characters/age-adjustment/edu-roll", { edu: a.EDU }, { signal: controller.signal });
                        if (!step?.success || !step.data)
                            throw new Error("教育成长检定失败，请重试。");
                        a.EDU = step.data.to;
                        steps.push("教育检定 " + (step.data.roll ?? "—") + "，EDU " + a.EDU);
                    }
                    log = steps.join(" / ");
                    adjusted = a;
                    rolledBase = base;
                }
                if (!dialog.open || owner !== currentPlayerId())
                    return;
                draft = buildIdeaDraft({ ...raw, name: name || raw.name || "", era: era || raw.era || "" }, adjusted, chosen);
                const remaining = (key, total) => total - draft.skills.reduce((sum, s) => sum + (s[key] || 0), 0);
                out.textContent = [draft.name + "　" + years + " 岁　" + draft.era + "　" + chosen.name,
                    log, "剩余职业点 " + remaining("occupationPoints", draft.occupationSkillPoints) +
                        "　剩余兴趣点 " + remaining("interestPoints", draft.personalInterestPoints),
                    draft.background.story || draft.background.appearance].join("\n");
                use.hidden = false;
                send.textContent = "保留骰点重新生成";
            }
            catch (error) {
                out.textContent = (error instanceof Error ? error.message : "生成失败") + " 原设定已保留。";
            }
            finally {
                fields.disabled = send.disabled = use.disabled = false;
                if (dialog.open)
                    out.scrollIntoView({ block: "nearest" });
            }
        };
    }
    function readPulp() {
        return normalizePulp({
            level: getInputValue("characterPulpLevel"),
            core: getInputValue("characterPulpCore"),
            archetype: getInputValue("characterPulpArchetype"),
            talents: getInputValue("characterPulpTalents").split("\n"),
            psychic: { name: getInputValue("heroPsychic"), value: getInputValue("heroPsychicValue"), pool: getInputValue("heroPsychicPool") },
            lore: { name: getInputValue("heroLore"), value: getInputValue("heroLoreValue"), pool: getInputValue("heroLorePool") },
            reloadWeapon: getInputValue("heroReload"),
            companion: getInputValue("heroAnimal")
        });
    }
    function syncSpecialties() {
        const talents = readPulp()?.talents || [];
        const hints = [];
        const fields = { Psychic: "灵能觉醒", Lore: "博学多才", Reload: "快速装填", Animal: "动物朋友" };
        for (const [key, name] of Object.entries(fields)) {
            const group = byId("hero" + key + "Fields");
            if (group)
                group.hidden = !talents.includes(name);
        }
        if (talents.some(t => t === "灵能觉醒" || t === "博学多才"))
            hints.push("专长与普通技能共用本职或兴趣点数，勿重复分配。");
        if (talents.includes("神话知识"))
            hints.push("保存后克苏鲁神话至少为 10，理智上限随之调整。");
        if (talents.includes("奇妙道具"))
            hints.push("进房后可在「怪奇技术」登记一件初始道具。");
        const box = byId("heroSpecialties");
        if (box)
            box.hidden = !hints.length && !Object.values(fields).some(t => talents.includes(t));
        setText("heroSpecialtyHint", hints.join(" "));
        refreshSkillPointSummary();
    }
    function validatePulp(pulp) {
        let error = "";
        if (!pulp.archetype)
            error = "请填写英雄类型。";
        else if (pulp.talents.length > PULP_PRESETS[pulp.level].talents)
            error = "天赋数量超出当前通俗档位。";
        else if (pulp.talents.some(item => item.length > 80))
            error = "每项英雄天赋最多 80 字。";
        else if (new Set(pulp.talents).size !== pulp.talents.length)
            error = "英雄天赋不能重复。";
        if (!error) {
            for (const spec of [pulp.psychic, pulp.lore]) {
                if (spec && (!spec.name || !Number.isInteger(spec.value) || spec.value < 1 || spec.value > 99))
                    error = "请填写专长名称，分配 1 至 99 点本职或兴趣点。";
            }
            const spent = calculateEditorSkillPointSpending(resolveOccupationFromInput(getInputValue("characterOccupation")));
            if ((pulp.psychic || pulp.lore) && (spent.occupation > Number(getInputValue("characterOccupationSkillPoints")) ||
                spent.personal > Number(getInputValue("characterPersonalInterestPoints"))))
                error = "专长和普通技能合计超出本职或兴趣点数。";
        }
        if (!error)
            return true;
        notify(error, "warning");
        byId(pulp.archetype ? "characterPulpTalents" : "characterPulpArchetype")?.focus();
        return false;
    }
    function syncArchetypeGuide(adoptCore = false) {
        const pulp = readPulp();
        if (!pulp)
            return;
        const profile = Object.hasOwn(PULP_ARCHETYPES, pulp.archetype) ? PULP_ARCHETYPES[pulp.archetype] : undefined;
        if (profile && adoptCore && !profile.cores.includes(pulp.core)) {
            setInputValue("characterPulpCore", profile.cores[0]);
        }
        const compatible = profile?.cores.some(key => key === getInputValue("characterPulpCore"));
        const options = profile?.cores.map(key => ATTRIBUTE_LABELS[key]).join("或");
        const note = pulp.archetype === "无情斗士" ? "该类型需选择「坚定不移」。" : "";
        setText("characterPulpCoreHint", profile
            ? `此类型核心为${options}。${compatible ? "" : "已选其他属性，请与 KP 确认。"}${note}`
            : "自定义英雄类型的核心属性与奖励技能请和 KP 确认。");
        setText("characterPulpBonusHint", profile
            ? `${pulp.archetype}可分配给${profile.examples}等技能，具体范围由 KP 核对。`
            : "只分配给英雄类型所列技能，由 KP 核对。");
        updateAttributeRollHints();
    }
    function syncPulpControls() {
        const pulp = readPulp();
        syncSpecialties();
        for (const id of ["characterPulpFields", "characterPulpBudget", "characterPulpBonusHeading"]) {
            const element = byId(id);
            if (element)
                element.hidden = !pulp;
        }
        const wound = byId("characterStatusMajorWound");
        if (wound) {
            wound.disabled = Boolean(pulp);
            if (pulp)
                wound.checked = false;
        }
        updateAgeAdjustmentVisibility(!getInputValue("characterEditingId") && !pulp && !ageAdjustmentApplied);
        setText("saveCharacter", saveProfileCopy ? "另存新卡" : "保存");
        setText("characterPulpCopyHint", saveProfileCopy ? "更换模式会另存到个人角色卡，原卡和旧团保留。" :
            activeGalleryEditId ? "如需更换模式，请先将广场卡应用到个人角色卡。" : "");
        if (pulp) {
            syncArchetypeGuide();
            const preset = PULP_PRESETS[pulp.level];
            setText("characterPulpTalentLabel", `英雄天赋 · 最多 ${preset.talents} 项`);
            setText("characterPulpHint", `生命上限按体质与体型之和除以 ${preset.divisor}，忽略重伤和年龄调整。` +
                (pulp.level === "low" ? "不可幸运避死。" : "幸运至少 30 点时可耗尽幸运避死。"));
        }
    }
    function changePulpLevel() {
        if (getInputValue("characterEditingId"))
            saveProfileCopy = true;
        syncPulpControls();
        // 重建点数列，并保留已经分配的职业、兴趣、成长点。
        editorSkills = readChecklistSkills();
        hydrateSkillChecklist(editorSkills);
        refreshEditorRuleSummary();
    }
    function rollEditorAttributes(coreOnly) {
        const pulp = readPulp();
        const attributes = randomizeAttributes(Math.random, loadRuleSettings(), pulp);
        const keys = coreOnly && pulp ? [pulp.core, "LUC"] : ATTRIBUTE_KEYS;
        keys.forEach((key) => setInputValue(`attribute${key}`, attributes[key]));
        if (!pulp)
            setInputValue("characterAge", attributes.AGE);
        if (pulp && (!getInputValue("characterEditingId") || saveProfileCopy)) {
            const rolled = readAttributes();
            setInputValue("characterCurrentHp", calculateMaxHp(rolled, pulp));
            setInputValue("characterCurrentMp", calculateMaxMp(rolled));
            setInputValue("characterInitialSan", rolled.POW);
            setInputValue("characterCurrentSan", rolled.POW);
        }
        refreshEditorRuleSummary();
    }
    function showPdfReview(draft) {
        const review = byId("characterPdfReview");
        if (!review)
            return;
        review.hidden = !draft;
        setText("characterPdfRecognized", draft ? `已识别 ${draft.recognized} 项` : "");
        byId("characterPdfWarnings")?.replaceChildren(...(draft?.warnings || []).map((warning) => {
            const item = document.createElement("li");
            item.textContent = warning;
            return item;
        }));
    }
    function openEditor(card, { galleryId = "", initialPulp, pdfDraft, ideaDraft } = {}) {
        if (card && !supportsCard(card)) {
            notify(foreignCardMessage(card), "error");
            return;
        }
        if (card?.playerId && !isCurrentUserElevated() && !isBoundToCurrentPlayer(card.playerId)) {
            notify("该角色卡已绑定其他玩家，当前玩家不能编辑。", "error");
            return;
        }
        // 预览只提供新卡的初始字段。草稿 ID 不进入编辑、武器加载或保存流程。
        const target = card ? cloneCard(card) : ideaDraft ?? createCharacterCard(pdfDraft
            ? { ...pdfDraft.character, id: "", playerId: currentPlayerId() }
            : initialPulp ? { pulp: initialPulp } : {});
        showPdfReview(pdfDraft);
        activeGalleryEditId = galleryId;
        saveProfileCopy = false;
        ageAdjustmentApplied = Boolean(ideaDraft);
        CUSTOM_WEAPONS = [];
        customWeaponsCardId = "";
        customWeaponsDirty = false;
        expandedWeaponCategories.clear();
        closeCustomWeaponForm();
        if (card?.id && !activeGalleryEditId) {
            void loadCustomWeapons(card.id);
        }
        setInputValue("characterEditingId", card?.id || "");
        const editKey = byId("characterEditingId");
        if (editKey)
            editKey.dataset.revision = card?.cardRevision || "";
        setInputValue("characterName", target.name);
        const boundPlayerId = target.playerId && target.playerId !== PLAYER_UNBOUND_LABEL
            ? target.playerId
            : (isCurrentUserElevated() ? "" : currentPlayerId());
        setPlayerBindingInputValue(boundPlayerId);
        setInputValue("characterEra", target.era);
        const level = byId("characterPulpLevel");
        if (level)
            level.disabled = Boolean(galleryId);
        setInputValue("characterPulpLevel", target.pulp?.level || "");
        setInputValue("characterPulpCore", target.pulp?.core || "STR");
        setInputValue("characterPulpArchetype", target.pulp?.archetype || "");
        setInputValue("characterPulpTalents", target.pulp?.talents.join("\n") || "");
        setInputValue("heroReload", target.pulp?.reloadWeapon || "");
        setInputValue("heroAnimal", target.pulp?.companion || "");
        for (const [key, spec] of [["Psychic", target.pulp?.psychic], ["Lore", target.pulp?.lore]]) {
            setInputValue("hero" + key, spec?.name || (key === "Psychic" ? "遥视" : ""));
            setInputValue("hero" + key + "Pool", spec?.pool || "interest");
            setInputValue("hero" + key + "Value", spec?.value || "");
        }
        setInputValue("characterOccupation", target.occupationName || getOccupation(target).name);
        setInputValue("characterCreditRating", target.creditRating || 0);
        setInputValue("characterAge", target.age);
        setInputValue("characterGender", target.gender);
        setInputValue("raceType", target.background.raceType);
        setInputValue("characterResidence", target.residence);
        setInputValue("characterBirthplace", target.birthplace);
        ATTRIBUTE_KEYS.forEach((key) => setInputValue(`attribute${key}`, target.attributes[key]));
        setInputValue("appearance", target.background.appearance);
        setInputValue("education", target.background.education);
        setInputValue("characterBio", target.background.story);
        setInputValue("traits", target.background.traits);
        setInputValue("characterArcaneTomes", target.background.arcaneTomes);
        setInputValue("characterSpells", target.background.spells);
        setInputValue("characterEncounters", target.background.encounters);
        setInputValue("characterIdeology", target.background.ideology);
        setInputValue("characterSignificantPeople", target.background.significantPeople);
        setInputValue("characterMeaningfulLocations", target.background.meaningfulLocations);
        setInputValue("characterTreasuredPossessions", target.background.treasuredPossessions);
        setInputValue("characterInjuriesScars", target.background.injuriesScars);
        setInputValue("characterPhobiasManias", target.background.phobiasManias);
        hydrateRelationshipRows(target.relationships);
        hydrateExperiencedScenarioRows(target.experiencedScenarios);
        setInputValue("characterEquipment", formatEquipment(target.equipment));
        setInputValue("characterCash", target.assets.cash);
        setInputValue("characterSpendingLevel", target.assets.spendingLevel);
        setInputValue("characterAssets", target.assets.assetsText);
        setInputValue("characterCurrentHp", target.currentHp);
        setInputValue("characterMaxHp", target.maxHp);
        setInputValue("characterCurrentMp", target.currentMp);
        setInputValue("characterMaxMp", target.maxMp);
        setInputValue("characterCurrentSan", target.currentSan);
        setInputValue("characterInitialSan", target.initialSan);
        setInputValue("characterMaxSan", target.maxSan);
        setInputValue("characterOccupationSkillPoints", target.occupationSkillPoints);
        setInputValue("characterPersonalInterestPoints", target.personalInterestPoints);
        setInputValue("characterOccupationSkillLimit", target.skillSuccessLimits.occupation);
        setInputValue("characterOtherSkillLimit", target.skillSuccessLimits.other);
        setInputValue("characterDamageBonus", target.damageBonus);
        setInputValue("characterBuild", target.build);
        setInputValue("characterArmor", target.armor);
        setInputValue("characterMov", target.mov);
        editorSkills = target.skills;
        occupationSkillPointsManuallyEdited = target.occupationSkillPoints !== calculateOccupationSkillPoints(target.attributes, target.occupationId);
        personalInterestPointsManuallyEdited = target.personalInterestPoints !== calculatePersonalInterestPoints(target.attributes);
        combatStatsManuallyEdited = false;
        setEditorStatus(target.status);
        syncPulpControls();
        updateUnbindButton(boundPlayerId);
        updateAvatarPreview(target.avatar);
        hydrateSkillChecklist(editorSkills);
        hydrateWeaponTable(target.weapons);
        refreshEditorRuleSummary();
        syncEditorCreditRating();
        renderOccupationHint();
        modal?.show();
    }
    function openNameGenerator() {
        const gender = normalizeNameGender(getInputValue("characterGender"));
        setInputValue("nameGenderSelect", gender);
        regenerateNamePreview();
        nameGeneratorModal?.show();
    }
    function regenerateNamePreview() {
        const region = (getInputValue("nameRegionSelect") || "china");
        const gender = (getInputValue("nameGenderSelect") || "unknown");
        pendingGeneratedName = generateRegionalName(region, gender);
        setText("generatedNamePreview", pendingGeneratedName);
    }
    function confirmGeneratedName() {
        if (pendingGeneratedName)
            setInputValue("characterName", pendingGeneratedName);
        nameGeneratorModal?.hide();
    }
    function occupationDisplayName(occupation) {
        return localizeOccupationName(occupation.nameKey, occupation.name) || occupation.name;
    }
    function occupationCategorySlug(categoryKey) {
        return categoryKey.split(".").pop() || categoryKey;
    }
    function occupationCategorySortIndex(categoryKey) {
        const index = OCCUPATION_CATEGORY_ORDER.indexOf(occupationCategorySlug(categoryKey));
        return index < 0 ? OCCUPATION_CATEGORY_ORDER.length : index;
    }
    function occupationCategoryGroups() {
        const groups = new Map();
        PRESET_OCCUPATIONS.forEach((occupation) => {
            const key = occupation.categoryKey || occupation.category || "other";
            const list = groups.get(key) || [];
            list.push(occupation);
            groups.set(key, list);
        });
        return Array.from(groups.entries()).map(([key, list]) => ({
            key,
            label: localizeOccupationCategory(key, list[0]?.category || key),
            occupations: [...list].sort((a, b) => (a.order || 0) - (b.order || 0) || a.name.localeCompare(b.name))
        })).sort((a, b) => occupationCategorySortIndex(a.key) - occupationCategorySortIndex(b.key));
    }
    function occupationSkillSummary(occupation) {
        // 延迟到渲染时求值：此时技能目录已加载，技能名可正确本地化。
        const labels = occupation.occupationSkillEntries?.length
            ? occupation.occupationSkillEntries.map(occupationSkillEntryLabel)
            : occupation.occupationSkills.map((skillKey) => formatSkillLabel(skillKey));
        return labels.join(localizeCatalogText("、"));
    }
    function renderOccupationTemplateCard(occupation) {
        const t = (key, fallback) => window.TrpgI18n?.t(key, fallback) || fallback;
        const [minCredit, maxCredit] = occupation.creditRating;
        return `
            <article class="occupation-template-card">
                <div class="occupation-template-card__head">
                    <strong class="occupation-template-card__name">${escapeHtml(occupationDisplayName(occupation))}</strong>
                    <button type="button" class="occupation-template-card__apply" data-occupation-id="${escapeHtml(occupation.id)}">${escapeHtml(t("occupation.card.apply", "就职"))}</button>
                </div>
                <p class="occupation-template-card__row"><span class="occupation-template-card__label">${escapeHtml(t("occupation.card.occupation_skills", "本职技能"))}</span>${escapeHtml(occupationSkillSummary(occupation))}</p>
                <p class="occupation-template-card__row"><span class="occupation-template-card__label">${escapeHtml(t("occupation.card.credit_rating", "信用评级"))}</span>${minCredit}~${maxCredit}</p>
                <p class="occupation-template-card__row"><span class="occupation-template-card__label">${escapeHtml(t("occupation.card.skill_points", "职业点数"))}</span>${escapeHtml(formatOccupationPointFormula(occupation.pointsFormula))}</p>
            </article>
        `;
    }
    function toggleOccupationCategory(header) {
        const grid = header.nextElementSibling;
        if (!(grid instanceof HTMLElement))
            return;
        const willOpen = grid.hidden;
        grid.hidden = !willOpen;
        header.classList.toggle("is-open", willOpen);
        header.setAttribute("aria-expanded", willOpen ? "true" : "false");
    }
    function openOccupationTemplatePicker() {
        const container = byId("occupationTemplateList");
        if (!container)
            return;
        container.innerHTML = occupationCategoryGroups().map((group) => `
            <section class="occupation-category">
                <button type="button" class="occupation-category-header" aria-expanded="false">
                    <span class="occupation-category-name">${escapeHtml(group.label)}</span>
                    <span class="occupation-category-count">${group.occupations.length}</span>
                    <i class="fa fa-chevron-right occupation-category-arrow" aria-hidden="true"></i>
                </button>
                <div class="occupation-category-grid" hidden>
                    ${group.occupations.map(renderOccupationTemplateCard).join("")}
                </div>
            </section>
        `).join("");
        container.querySelectorAll(".occupation-category-header").forEach((header) => {
            header.addEventListener("click", () => toggleOccupationCategory(header));
        });
        container.querySelectorAll("[data-occupation-id]").forEach((button) => {
            button.addEventListener("click", () => applyOccupationTemplate(button.dataset.occupationId || ""));
        });
        occupationTemplateModal?.show();
    }
    /** 就职：写职业名 → 自动勾选确定本职技能 → 写专精 → 生成职业点数 → 刷新提示行。 */
    function applyOccupationTemplate(occupationId) {
        const occupation = getOccupationById(occupationId);
        if (!occupation.id)
            return;
        setInputValue("characterOccupation", occupationDisplayName(occupation));
        occupationSkillPointsManuallyEdited = false;
        // 清空所有打勾与专精，随后由 normalizeSkills 按「确定本职技能」重新勾选。
        const cleared = readChecklistSkills().map((skill) => {
            const next = { ...skill, checked: false, occupation: false, isProfessional: false };
            delete next.specialtyKey;
            return next;
        });
        activeSkillCategoryFilter = "全部技能";
        document.querySelectorAll("#characterSkillCategoryFilters [data-skill-category]").forEach((item) => {
            item.classList.toggle("is-active", item.dataset.skillCategory === activeSkillCategoryFilter);
        });
        editorSkills = normalizeSkills(mergeSkillCatalog(cleared), readAttributes(), occupation, readPulp());
        hydrateSkillChecklist(editorSkills);
        // 带专精的确定条目：复用专精接口写入并重算基础值（模糊条目不打勾、不写专精）。
        (occupation.occupationSkillEntries || [])
            .filter((entry) => entry.skillKey && entry.specialtyKey)
            .forEach((entry) => {
            const row = editorSkills.find((skill) => resolveSkillKey(skill) === entry.skillKey);
            if (row)
                applySkillSpecialty(row.id, entry.specialtyKey || "");
        });
        refreshEditorRuleSummary();
        renderOccupationHint();
        occupationTemplateModal?.hide();
    }
    /** 技能列表上方的一行提示：职业名 / 信用评级 / 全部本职技能（含模糊表述）。 */
    function renderOccupationHint() {
        const hint = byId("characterOccupationHint");
        if (!hint)
            return;
        const occupation = resolveOccupationFromInput(getInputValue("characterOccupation"));
        if (!occupation.id) {
            hint.hidden = true;
            hint.innerHTML = "";
            return;
        }
        const t = (key, fallback) => window.TrpgI18n?.t(key, fallback) || fallback;
        const separator = `<span class="character-occupation-hint__sep">|</span>`;
        hint.innerHTML = [
            `<strong class="character-occupation-hint__title">${escapeHtml(t("occupation.hint.title", "【提示】"))}</strong>`,
            `<span>${escapeHtml(t("occupation.hint.occupation", "职业名"))}: ${escapeHtml(occupationDisplayName(occupation))}</span>`,
            separator,
            `<span>${escapeHtml(t("occupation.hint.credit_rating", "信用评级"))}: ${occupation.creditRating[0]}~${occupation.creditRating[1]}</span>`,
            separator,
            `<span>${escapeHtml(t("occupation.hint.skills", "本职技能"))}: ${escapeHtml(occupationSkillSummary(occupation))}</span>`
        ].join("");
        hint.hidden = false;
    }
    function hydrateRuleSettingsPanel() {
        const settings = loadRuleSettings();
        setInputValue("attributeRatioPercent", settings.attributeRatioPercent);
        setInputValue("maxCardsPerUser", settings.maxCardsPerUser);
        setInputValue("weaponSlotCount", settings.weaponSlotCount);
        setCheckboxValue("allowSkillBaseEdit", settings.allowSkillBaseEdit);
        ATTRIBUTE_KEYS.forEach((key) => setInputValue(`attributeRoll${key}`, settings.attributeRolls[key]));
        setText("characterRuleSettingsMessage", "");
    }
    async function saveRuleSettingsFromPanel() {
        const nextSettings = normalizeRuleSettings({
            attributeRatioPercent: Number(getInputValue("attributeRatioPercent")),
            maxCardsPerUser: Number(getInputValue("maxCardsPerUser")),
            weaponSlotCount: Number(getInputValue("weaponSlotCount")),
            allowSkillBaseEdit: getCheckboxValue("allowSkillBaseEdit"),
            attributeRolls: ATTRIBUTE_KEYS.reduce((rolls, key) => {
                rolls[key] = getInputValue(`attributeRoll${key}`) || DEFAULT_ATTRIBUTE_ROLLS[key];
                return rolls;
            }, {})
        });
        persistRuleSettings(nextSettings);
        const generalConfig = global.configManager?.getConfig("general") || {};
        const characterRules = {
            ...(getConfigSection("character_rules") || {}),
            attribute_ratio_percent: nextSettings.attributeRatioPercent,
            max_cards_per_user: nextSettings.maxCardsPerUser,
            weapon_slot_count: nextSettings.weaponSlotCount,
            allow_skill_base_edit: nextSettings.allowSkillBaseEdit,
            ...ATTRIBUTE_KEYS.reduce((rolls, key) => {
                rolls[`attribute_roll_${key.toLowerCase()}`] = nextSettings.attributeRolls[key];
                return rolls;
            }, {})
        };
        const saved = await global.configManager?.saveConfig("general", {
            ...generalConfig,
            character_rules: characterRules
        });
        setText("characterRuleSettingsMessage", saved === false ? "角色卡规则保存失败" : "角色卡规则已保存");
        refreshEditorRuleSummary();
    }
    function skillNameById(skillId) {
        const base = BASE_SKILLS.find((skill) => skill.id === skillId || (skill.skillKey || skill.id) === skillId);
        if (base)
            return base.name;
        const catalog = SKILL_CATALOG.find((entry) => entry.key === skillId);
        return catalog ? SKILL_LOCALE_MAP[catalog.labelKey] || skillId : skillId;
    }
    function skillKeyByName(name, fallback = "") {
        const text = String(name || "").trim();
        if (!text)
            return fallback;
        const exact = SKILL_KEY_BY_LABEL[text];
        if (exact)
            return exact;
        // Legacy exports store specialties in the display name, e.g.
        // "格斗(斗殴)" or "母语:汉语". Resolve those to the catalog's base key.
        const baseName = text.replace(/[(:：].*$/, "").trim();
        if (baseName && SKILL_KEY_BY_LABEL[baseName])
            return SKILL_KEY_BY_LABEL[baseName];
        const prefixMatch = Object.entries(SKILL_KEY_BY_LABEL).find(([label]) => Boolean(label) && (text.startsWith(`${label}(`) || text.startsWith(`${label}:`) || text.startsWith(`${label}：`)));
        return prefixMatch?.[1] || fallback || text;
    }
    function skillCategoryByKey(skillKey) {
        const catalog = SKILL_CATALOG.find((entry) => entry.key === skillKey);
        return catalog?.category || "其他";
    }
    function skillBaseByKey(skillKey, fallbackGroup = "") {
        const catalog = SKILL_CATALOG.find((entry) => entry.key === skillKey);
        if (catalog)
            return catalog.base;
        const group = TEST_CHARACTER_SKILL_GROUPS[fallbackGroup];
        return typeof group === "string" ? 0 : 0;
    }
    function formatOccupationPointFormula(formula) {
        return formula.map((term) => {
            if (typeof term === "string")
                return term;
            // 「或」项：按候选属性展示为「DEX或POW * 2」。
            if (term.choose?.length)
                return `${term.choose.join(localizeCatalogText("或"))} * ${term.multiplier}`;
            return `${term.attribute} * ${term.multiplier}`;
        }).join(" + ");
    }
    function handleAvatarUpload(event) {
        const input = event.target;
        const file = input?.files?.[0];
        if (!file)
            return;
        const reader = new FileReader();
        reader.onload = () => {
            input.dataset.avatar = String(reader.result || "");
            updateAvatarPreview(input.dataset.avatar);
        };
        reader.readAsDataURL(file);
    }
    function updateAvatarPreview(src) {
        const image = byId("characterAvatarPreviewImage");
        if (!image)
            return;
        // 未设置头像时回退为「角色名首字」文字头像，项目已不再有内置默认头像图。
        const nameField = byId("characterName");
        image.src = TrpgAvatar.resolveAvatarSrc(nameField?.value || "?", src);
    }
    function setInputValue(id, value) {
        const field = byId(id);
        if (field)
            field.value = String(value ?? "");
    }
    function setCheckboxValue(id, checked) {
        const field = byId(id);
        if (field)
            field.checked = checked;
    }
    function setText(id, value) {
        const element = byId(id);
        if (element)
            element.textContent = value;
    }
    function setButtonBusy(id, busy) {
        const button = byId(id);
        if (!button)
            return;
        button.disabled = busy;
        button.dataset.busy = busy ? "true" : "false";
    }
    function getInputValue(id) {
        return byId(id)?.value.trim() || "";
    }
    function getCheckboxValue(id) {
        return byId(id)?.checked || false;
    }
    function readAttributes() {
        const coreAttributes = Object.fromEntries(ATTRIBUTE_KEYS.map((key) => [key, Number(getInputValue(`attribute${key}`))]));
        coreAttributes.AGE = Number(getInputValue("characterAge"));
        return normalizeAttributes(coreAttributes);
    }
    function setEditorStatus(status) {
        Object.keys(STATUS_FIELD_IDS).forEach((key) => {
            setCheckboxValue(STATUS_FIELD_IDS[key], status[key]);
        });
    }
    function readEditorStatus() {
        return Object.keys(STATUS_FIELD_IDS).reduce((status, key) => {
            status[key] = getCheckboxValue(STATUS_FIELD_IDS[key]);
            return status;
        }, normalizeStatus());
    }
    function updateUnbindButton(playerId) {
        const button = byId("unbindCharacterPlayer");
        if (!button)
            return;
        button.hidden = !isCurrentUserElevated() || !playerId || playerId === PLAYER_UNBOUND_LABEL;
    }
    function unbindCharacterPlayerFromEditor() {
        if (!isCurrentUserElevated()) {
            notify("只有管理员可以解绑角色卡玩家。", "error");
            return;
        }
        setPlayerBindingInputValue("");
    }
    function syncAttributeDerivedFields(attributes = readAttributes()) {
        const ratioPercent = loadRuleSettings().attributeRatioPercent;
        ATTRIBUTE_KEYS.forEach((key) => {
            const derived = calculateAttributeDisplayValues(attributes[key], ratioPercent);
            setInputValue(`attribute${key}Half`, derived.half);
            setInputValue(`attribute${key}Ratio`, derived.ratio);
        });
    }
    function syncEditorResourceLimits(attributes = readAttributes()) {
        const pulp = readPulp();
        const fullHealth = getInputValue("characterCurrentHp") === getInputValue("characterMaxHp");
        const maxHp = calculateMaxHp(attributes, pulp);
        const maxMp = calculateMaxMp(attributes);
        const maxSan = calculateMaxSan(attributes, mythosSkillValue(readChecklistSkills()));
        setInputValue("characterMaxHp", maxHp);
        setInputValue("characterMaxMp", maxMp);
        setInputValue("characterMaxSan", maxSan);
        const newProfile = saveProfileCopy || (pulp && !getInputValue("characterEditingId"));
        setInputValue("characterCurrentHp", newProfile && fullHealth ? maxHp : clampNumber(getInputValue("characterCurrentHp"), 0, maxHp, maxHp));
        setInputValue("characterCurrentMp", clampNumber(getInputValue("characterCurrentMp"), 0, maxMp, maxMp));
        setInputValue("characterCurrentSan", clampNumber(getInputValue("characterCurrentSan"), 0, maxSan, Math.min(attributes.POW, maxSan)));
        setInputValue("characterInitialSan", clampNumber(getInputValue("characterInitialSan"), 0, maxSan, Math.min(attributes.POW, maxSan)));
    }
    function syncEditorCombatStats(attributes = readAttributes(), force = false) {
        if (combatStatsManuallyEdited && !force)
            return;
        const damage = calculateBuildAndDamageBonus(attributes);
        setInputValue("characterDamageBonus", damage.damageBonus);
        setInputValue("characterBuild", damage.build);
        setInputValue("characterMov", calculateMov(attributes, readPulp()));
        if (!getInputValue("characterArmor"))
            setInputValue("characterArmor", 0);
    }
    function updateAttributeRollHints() {
        const rolls = profileRolls(loadRuleSettings(), readPulp());
        document.querySelectorAll("[data-attribute-roll]").forEach((element) => {
            const key = element.dataset.attributeRoll;
            if (key && ATTRIBUTE_KEYS.includes(key))
                element.textContent = rolls[key];
        });
    }
    function readChecklistSkills() {
        const body = byId("characterSkillTableBody");
        if (!body)
            return editorSkills.length ? editorSkills : normalizeSkills(undefined, readAttributes(), resolveOccupationFromInput(getInputValue("characterOccupation")), readPulp());
        const rows = Array.from(body.querySelectorAll("tr[data-skill-row-id]"));
        if (!rows.length)
            return normalizeSkills(editorSkills.length ? editorSkills : undefined, readAttributes(), resolveOccupationFromInput(getInputValue("characterOccupation")), readPulp());
        return rows.map((row) => {
            const rowId = row.dataset.skillRowId || "";
            const skillKey = row.dataset.skillKey || rowId.split("__")[0] || rowId;
            const baseSkill = BASE_SKILLS.find((skill) => skill.id === rowId) || BASE_SKILLS.find((skill) => (skill.skillKey || skill.id) === skillKey);
            const occupation = row.querySelector("[data-skill-occupation-checkbox]")?.checked || false;
            const base = readSkillRowNumber(row, "base", 0);
            const occupationPoints = readSkillRowNumber(row, "occupationPoints", 0);
            const interestPoints = readSkillRowNumber(row, "interestPoints", 0);
            const growthPoints = readSkillRowNumber(row, "growthPoints", 0);
            const bonusPoints = readSkillRowNumber(row, "bonusPoints", 0);
            const value = clampNumber(base + occupationPoints + interestPoints + bonusPoints + growthPoints, 0, 99, base);
            const name = isCustomSkill(skillKey) ? readCustomSkillName(row) || skillNameById(skillKey) : baseSkill?.name || skillNameById(skillKey);
            const result = {
                ...(baseSkill || {}),
                id: rowId,
                skillKey,
                name,
                base,
                value,
                category: row.dataset.skillCategory || baseSkill?.category || "其他",
                checked: occupation,
                occupation,
                isProfessional: occupation,
                occupationPoints,
                interestPoints,
                ...(bonusPoints ? { bonusPoints } : {}),
                growthPoints
            };
            const specialtyKey = String(editorSkills.find((item) => item.id === rowId)?.specialtyKey || "").trim();
            if (specialtyKey)
                result.specialtyKey = specialtyKey;
            if (isUserDefinedBaseSkill(skillKey))
                result.customBase = true;
            return result;
        });
    }
    function readCustomSkillName(row) {
        return String(row.querySelector("[data-custom-skill-name]")?.value || "").trim().slice(0, 40);
    }
    function syncCustomSkillDisplayName(row) {
        const skillKey = row.dataset.skillKey || "";
        if (!isCustomSkill(skillKey))
            return;
        const display = row.querySelector("[data-skill-display-name]");
        if (display)
            display.textContent = readCustomSkillName(row) || skillNameById(skillKey);
    }
    function readSkillRowNumber(row, kind, fallback) {
        const selectors = {
            base: "[data-skill-base]",
            occupationPoints: "[data-skill-occupation-points]",
            interestPoints: "[data-skill-interest-points]",
            bonusPoints: "[data-skill-bonus-points]",
            growthPoints: "[data-skill-growth-points]"
        };
        const element = row.querySelector(selectors[kind]);
        const value = element instanceof HTMLInputElement ? element.value : element?.textContent;
        return clampNumber(value, 0, 99, fallback);
    }
    function refreshSkillTableVisibility() {
        const body = byId("characterSkillTableBody");
        if (!body)
            return;
        body.querySelectorAll("tr[data-skill-row-id]").forEach((row) => {
            const category = row.dataset.skillCategory || "其他";
            row.hidden = activeSkillCategoryFilter !== "全部技能" && category !== activeSkillCategoryFilter;
        });
    }
    function refreshSkillTableCalculations() {
        const body = byId("characterSkillTableBody");
        if (!body)
            return;
        body.querySelectorAll("tr[data-skill-row-id]").forEach((row) => refreshSkillRowCalculations(row));
        refreshSkillPointSummary();
        refreshWeaponSuccessRates();
        syncEditorCreditRating();
    }
    // 技能上限输入框正在输入（input 事件）时使用：只根据每个技能自身的数值重算派生阈值，
    // 不使用尚未输入完整的中间上限去裁剪各技能点数，避免“输入 9 后所有技能上限都变成 9 且无法恢复”。
    function refreshSkillTableThresholds() {
        const body = byId("characterSkillTableBody");
        if (!body)
            return;
        body.querySelectorAll("tr[data-skill-row-id]").forEach((row) => refreshSkillRowCalculations(row, false));
        refreshSkillPointSummary();
        refreshWeaponSuccessRates();
        syncEditorCreditRating();
    }
    function refreshSkillRowCalculations(row, applyLimitCaps = true) {
        const occupationCheckbox = row.querySelector("[data-skill-occupation-checkbox]");
        const occupationInput = row.querySelector("[data-skill-occupation-points]");
        const interestInput = row.querySelector("[data-skill-interest-points]");
        const growthInput = row.querySelector("[data-skill-growth-points]");
        const successOutput = row.querySelector("[data-skill-success]");
        const hardOutput = row.querySelector("[data-skill-hard]");
        const extremeOutput = row.querySelector("[data-skill-extreme]");
        const base = readSkillRowNumber(row, "base", 0);
        const isOccupation = Boolean(occupationCheckbox?.checked);
        row.dataset.skillOccupation = isOccupation ? "1" : "0";
        if (occupationInput) {
            occupationInput.disabled = !isOccupation;
            if (!isOccupation && Number(occupationInput.value || 0) > 0) {
                occupationInput.value = "0";
                notify("只有本职技能才能添加点数", "error");
            }
            // 仅在提交（applyLimitCaps）时用上限裁剪点数，输入过程中保留玩家已填写的点数
            if (applyLimitCaps) {
                occupationInput.value = String(clampNumber(occupationInput.value, 0, getSkillLimit("occupation"), 0));
            }
        }
        if (applyLimitCaps && interestInput)
            interestInput.value = String(clampNumber(interestInput.value, 0, getSkillLimit("other"), 0));
        if (applyLimitCaps && growthInput)
            growthInput.value = String(clampNumber(growthInput.value, 0, getSkillLimit("other"), 0));
        enforceSkillPointBudgets();
        const occupationPoints = readSkillRowNumber(row, "occupationPoints", 0);
        const interestPoints = readSkillRowNumber(row, "interestPoints", 0);
        const growthPoints = readSkillRowNumber(row, "growthPoints", 0);
        const bonusPoints = readSkillRowNumber(row, "bonusPoints", 0);
        const total = base + occupationPoints + interestPoints + bonusPoints + growthPoints;
        // 输入过程中按技能自身数值展示成功率；提交后再套用技能上限裁剪
        // 类型奖励不消耗职业额度，含奖励的技能总值与服务端同样封顶 99。
        const success = applyLimitCaps && !bonusPoints ? clampNumber(total, 0, getSkillLimit("occupation"), base) : clampNumber(total, 0, 99, base);
        if (successOutput)
            successOutput.textContent = String(success);
        if (hardOutput)
            hardOutput.textContent = String(Math.floor(success / 2));
        if (extremeOutput)
            extremeOutput.textContent = String(Math.floor(success / 5));
        refreshSkillPointSummary();
        syncEditorCreditRating();
    }
    function enforceSkillPointBudgets() {
        const body = byId("characterSkillTableBody");
        if (!body)
            return;
        const occupationTotal = clampNumber(getInputValue("characterOccupationSkillPoints"), 0, 999, 0);
        const interestTotal = clampNumber(getInputValue("characterPersonalInterestPoints"), 0, 999, 0);
        clampColumnToBudget(Array.from(body.querySelectorAll("[data-skill-occupation-points]")), occupationTotal);
        clampColumnToBudget(Array.from(body.querySelectorAll("[data-skill-interest-points]")), interestTotal);
    }
    function clampColumnToBudget(inputs, budget) {
        let total = 0;
        inputs.forEach((input) => {
            const value = clampNumber(input.value, 0, 99, 0);
            const allowed = Math.max(0, budget - total);
            const nextValue = Math.min(value, allowed);
            if (nextValue !== value)
                input.value = String(nextValue);
            total += nextValue;
        });
    }
    function refreshEditorRuleSummary() {
        const attributes = readAttributes();
        setText("attributeBaseTotal", String(calculateAttributeBaseTotal(attributes)));
        syncAttributeDerivedFields(attributes);
        syncEditorResourceLimits(attributes);
        syncEditorCombatStats(attributes);
        syncGeneratedSkillPointInputs(false);
        refreshSkillTableCalculations();
        refreshSkillPointSummary();
        updateAttributeRollHints();
        syncEditorCreditRating();
    }
    function syncGeneratedSkillPointInputs(force) {
        if (force || !occupationSkillPointsManuallyEdited) {
            setGeneratedOccupationSkillPoints();
        }
        if (force || !personalInterestPointsManuallyEdited) {
            setGeneratedPersonalInterestPoints();
        }
        refreshSkillPointSummary();
    }
    function setGeneratedOccupationSkillPoints() {
        setInputValue("characterOccupationSkillPoints", calculateOccupationSkillPoints(readAttributes(), resolveOccupationIdFromInput(getInputValue("characterOccupation"))));
    }
    function setGeneratedPersonalInterestPoints() {
        setInputValue("characterPersonalInterestPoints", calculatePersonalInterestPoints(readAttributes()));
    }
    function spentBonusPoints(except) {
        const inputs = byId("characterSkillTableBody")?.querySelectorAll("[data-skill-bonus-points]");
        if (!inputs)
            return 0;
        return Array.from(inputs).reduce((sum, input) => input === except ? sum : sum + clampNumber(input.value, 0, 99, 0), 0);
    }
    function refreshSkillPointSummary() {
        if (getInputValue("characterPulpLevel"))
            setText("characterPulpRemaining", `类型奖励剩余 ${100 - spentBonusPoints()} / 100`);
        const occupation = resolveOccupationFromInput(getInputValue("characterOccupation"));
        const spent = calculateEditorSkillPointSpending(occupation);
        const occupationTotal = clampNumber(getInputValue("characterOccupationSkillPoints"), 0, 999, 0);
        const personalTotal = clampNumber(getInputValue("characterPersonalInterestPoints"), 0, 999, 0);
        setText("characterOccupationSkillPointsRemaining", `剩余 ${Math.max(0, occupationTotal - spent.occupation)}`);
        setText("characterPersonalInterestPointsRemaining", `剩余 ${Math.max(0, personalTotal - spent.personal)}`);
    }
    function calculateEditorSkillPointSpending(occupation) {
        const body = byId("characterSkillTableBody");
        if (!body)
            return { occupation: 0, personal: 0 };
        const rows = Array.from(body.querySelectorAll("tr[data-skill-row-id]"));
        const pulp = readPulp();
        const initial = { occupation: 0, personal: 0 };
        for (const spec of [pulp?.psychic, pulp?.lore]) {
            if (spec && spec.value > 0)
                initial[spec.pool === "occupation" ? "occupation" : "personal"] += spec.value;
        }
        return rows.reduce((summary, row) => {
            const occupationInput = row.querySelector("[data-skill-occupation-points]");
            const interestInput = row.querySelector("[data-skill-interest-points]");
            summary.occupation += clampNumber(occupationInput?.value, 0, 99, 0);
            summary.personal += clampNumber(interestInput?.value, 0, 99, 0);
            return summary;
        }, initial);
    }
    function resolveEditorPlayerId(existing) {
        const boundDisplayValue = getInputValue("characterBoundPlayer").trim();
        if (isCurrentUserElevated()) {
            if (!boundDisplayValue || boundDisplayValue === PLAYER_UNBOUND_LABEL)
                return "";
            const matchedUser = assignableUsers.find((user) => {
                const userId = String(user.id);
                return userId === boundDisplayValue || user.username === boundDisplayValue;
            });
            return matchedUser ? String(matchedUser.id) : boundDisplayValue;
        }
        if (existing?.playerId && !isBoundToCurrentPlayer(existing.playerId))
            return existing.playerId;
        return currentPlayerId();
    }
    function validatePlayerBinding(cardId, playerId, existing) {
        if (!playerId)
            return true;
        if (!isCurrentUserElevated() && existing?.playerId && !isBoundToCurrentPlayer(existing.playerId)) {
            notify("该角色卡已绑定其他玩家，当前玩家不能使用。", "error");
            return false;
        }
        if (!isCurrentUserElevated() && existing?.playerId && existing.playerId !== playerId) {
            notify("该角色卡已绑定其他玩家，只有管理员可以解绑后重新绑定。", "error");
            return false;
        }
        return true;
    }
    async function saveFromEditor() {
        if (characterSaveInFlight)
            return;
        const editingId = getInputValue("characterEditingId");
        const pulp = readPulp();
        if (pulp && !validatePulp(pulp))
            return;
        if (pulp && spentBonusPoints() > 100) {
            notify("类型奖励最多分配 100 点。", "warning");
            return;
        }
        const original = (activeGalleryEditId ? galleryCards : cards).find((card) => card.id === editingId);
        const copy = saveProfileCopy || Boolean(original && original.pulp?.level !== pulp?.level);
        if (copy && (activeGalleryEditId || !canCreateCharacterCard()))
            return;
        const existing = copy ? undefined : original;
        const attributes = readAttributes();
        const skills = readChecklistSkills();
        if (pulp?.talents.includes("神话知识")) {
            const mythos = skills.find(skill => skill.skillKey === MYTHOS_SKILL_KEY || skill.name === "克苏鲁神话");
            if (mythos && mythos.value < 10) {
                mythos.growthPoints = (mythos.growthPoints || 0) + 10 - mythos.value;
                mythos.value = 10;
            }
        }
        const maxHp = calculateMaxHp(attributes, pulp);
        const maxMp = calculateMaxMp(attributes);
        const maxSan = calculateMaxSan(attributes, mythosSkillValue(skills));
        const nextCardId = (!copy && editingId) || `investigator-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
        const playerId = resolveEditorPlayerId(existing);
        if (!validatePlayerBinding(nextCardId, playerId, existing))
            return;
        const avatarInput = byId("characterAvatarUpload");
        const age = Number(getInputValue("characterAge") || attributes.AGE);
        attributes.AGE = clampNumber(age, 15, 99, attributes.AGE);
        const occupationName = resolveOccupationNameFromInput(getInputValue("characterOccupation"));
        const cardInput = {
            ...existing,
            ...(pulp ? { pulp } : {}),
            id: nextCardId,
            // 新卡不能带原卡的修订号，服务器会把它判定为过期编辑。
            cardRevision: copy ? "" : byId("characterEditingId")?.dataset.revision || "",
            name: getInputValue("characterName") || generateInvestigatorName(),
            playerId,
            era: getInputValue("characterEra") || "1920s",
            gender: getInputValue("characterGender"),
            occupationId: resolveOccupationIdFromInput(occupationName),
            occupationName,
            creditRating: readEditorCreditRating(),
            avatar: avatarInput?.dataset.avatar || original?.avatar || "",
            residence: getInputValue("characterResidence"),
            birthplace: getInputValue("characterBirthplace"),
            attributes,
            currentHp: clampNumber(getInputValue("characterCurrentHp"), 0, maxHp, maxHp),
            currentMp: clampNumber(getInputValue("characterCurrentMp"), 0, maxMp, maxMp),
            magicPoints: clampNumber(getInputValue("characterCurrentMp"), 0, maxMp, maxMp),
            maxMp,
            initialSan: clampNumber(getInputValue("characterInitialSan"), 0, maxSan, Math.min(attributes.POW, maxSan)),
            currentSan: clampNumber(getInputValue("characterCurrentSan"), 0, maxSan, Math.min(attributes.POW, maxSan)),
            status: readEditorStatus(),
            occupationSkillPoints: clampNumber(getInputValue("characterOccupationSkillPoints"), 0, 999, calculateOccupationSkillPoints(attributes, resolveOccupationIdFromInput(occupationName))),
            personalInterestPoints: clampNumber(getInputValue("characterPersonalInterestPoints"), 0, 999, calculatePersonalInterestPoints(attributes)),
            skillSuccessLimits: {
                occupation: clampNumber(getInputValue("characterOccupationSkillLimit"), 0, 99, 75),
                other: clampNumber(getInputValue("characterOtherSkillLimit"), 0, 99, 50)
            },
            skills,
            weapons: readWeaponRows(),
            damageBonus: getInputValue("characterDamageBonus") || calculateBuildAndDamageBonus(attributes).damageBonus,
            build: clampNumber(getInputValue("characterBuild"), -2, 99, calculateBuildAndDamageBonus(attributes).build),
            armor: clampNumber(getInputValue("characterArmor"), 0, 99, 0),
            mov: clampNumber(getInputValue("characterMov"), 0, 99, calculateMov(attributes, pulp)),
            equipment: parseEquipment(getInputValue("characterEquipment")),
            assets: readEditorAssets(),
            background: {
                ...normalizeBackground(original?.background),
                appearance: getInputValue("appearance"),
                education: getInputValue("education"),
                story: getInputValue("characterBio"),
                traits: getInputValue("traits"),
                arcaneTomes: getInputValue("characterArcaneTomes"),
                spells: getInputValue("characterSpells"),
                encounters: getInputValue("characterEncounters"),
                ideology: getInputValue("characterIdeology"),
                significantPeople: getInputValue("characterSignificantPeople"),
                meaningfulLocations: getInputValue("characterMeaningfulLocations"),
                treasuredPossessions: getInputValue("characterTreasuredPossessions"),
                injuriesScars: getInputValue("characterInjuriesScars"),
                phobiasManias: getInputValue("characterPhobiasManias"),
                raceType: getInputValue("raceType") || "人类"
            },
            relationships: readRelationshipRows(),
            experiencedScenarios: readExperiencedScenarioRows()
        };
        const card = createCharacterCard(cardInput);
        if (!validatePlayerBinding(card.id, card.playerId, existing))
            return;
        characterSaveInFlight = true;
        setButtonBusy("saveCharacter", true);
        let savedCard = null;
        try {
            savedCard = activeGalleryEditId ? await saveGalleryCardToServer(card) : await saveCardToServer(card);
        }
        finally {
            characterSaveInFlight = false;
            setButtonBusy("saveCharacter", false);
        }
        if (!savedCard)
            return;
        if (!activeGalleryEditId && (customWeaponsDirty || (copy && CUSTOM_WEAPONS.length > 0))) {
            await persistCustomWeapons(savedCard.id);
        }
        if (activeGalleryEditId) {
            galleryCards = galleryCards.map((item) => item.id === activeGalleryEditId ? savedCard : item);
            activeGalleryEditId = "";
            renderCharacterGallery();
            modal?.hide();
            return;
        }
        cards = existing ? cards.map((item) => item.id === editingId ? savedCard : item) : [savedCard, ...cards];
        activeCardId = savedCard.id;
        renderList();
        openCharacterDetail(savedCard.id);
        window.dispatchEvent(new CustomEvent("trpg:character-saved", {
            detail: { cardId: savedCard.id, rulesetId: RULESET_ID, pulpLevel: savedCard.pulp?.level || "" }
        }));
        modal?.hide();
    }
    function render(refresh = true) {
        renderList(refresh);
        renderCharacterGallery();
        showCharacterList();
    }
    /** 统一角色卡列表由页面外壳渲染；本模块只在没有外壳时给出说明。 */
    function unifiedListBridge() {
        const bridge = global.TrpgCharacterListBridge;
        if (!bridge?.enabled || typeof bridge.render !== "function")
            return null;
        return bridge;
    }
    function renderList(refresh = true) {
        const bridge = unifiedListBridge();
        if (bridge) {
            bridge.render(refresh);
            return;
        }
        const list = byId("characterList");
        if (!list)
            return;
        list.innerHTML = `<div class="character-empty-filter">角色卡列表需要页面外壳提供统一渲染。</div>`;
    }
    /**
     * 批量管理通用逻辑：个人角色卡列表（card）与角色卡广场（gallery）复用同一套
     * 工具栏更新、选中切换与批量删除流程，仅数据源与权限判定不同。
     */
    function characterBatchText(key, fallback, values = {}) {
        return window.TrpgI18n?.t(key, fallback, values) || fallback;
    }
    function characterBatchElements(target) {
        const dom = CHARACTER_BATCH_DOM[target];
        return {
            dom,
            toolbar: byId(dom.toolbar),
            count: byId(dom.count),
            selectAll: byId(dom.selectAll),
            deleteBtn: byId(dom.deleteBtn),
            exitBtn: byId(dom.exitBtn),
            toggle: byId(dom.toggle),
            list: byId(dom.listId)
        };
    }
    function pruneCharacterBatchSelection(target) {
        const state = characterBatchStates[target];
        const source = target === "gallery" ? galleryCards : cards;
        [...state.selected].forEach((id) => {
            if (!source.some((card) => card.id === id))
                state.selected.delete(id);
        });
    }
    function updateCharacterBatchToolbar(target) {
        const { toolbar, count, selectAll, deleteBtn, toggle, list } = characterBatchElements(target);
        const state = characterBatchStates[target];
        toggle?.classList.toggle("active", state.mode);
        if (!toolbar)
            return;
        toolbar.hidden = !state.mode;
        const selectedCount = state.selected.size;
        if (count) {
            count.textContent = selectedCount > 0
                ? characterBatchText("common.batch.selected", `已选 ${selectedCount} 项`, { count: selectedCount })
                : "";
        }
        if (selectAll) {
            const selectable = list ? list.querySelectorAll("[data-batch-selectable='true']").length : 0;
            selectAll.checked = selectable > 0 && selectedCount === selectable;
            selectAll.indeterminate = selectedCount > 0 && selectedCount < selectable;
            selectAll.disabled = selectable === 0;
        }
        if (deleteBtn)
            deleteBtn.disabled = selectedCount === 0;
        if (target === "gallery") {
            const exportBtn = byId("exportGalleryCharacter");
            if (exportBtn) {
                exportBtn.disabled = selectedCount === 0;
                exportBtn.title = selectedCount > 0
                    ? `导出选中的 ${selectedCount} 张广场角色`
                    : "请先在批量管理中勾选要导出的广场角色";
            }
        }
    }
    function setCharacterBatchMode(target, enabled) {
        const state = characterBatchStates[target];
        if (state.mode === enabled)
            return;
        state.mode = enabled;
        if (!enabled)
            state.selected.clear();
        if (target === "gallery")
            renderCharacterGallery();
        else
            renderList();
    }
    function toggleCharacterBatchSelection(target, id, cardElement) {
        if (!id)
            return;
        const state = characterBatchStates[target];
        const nowSelected = !state.selected.has(id);
        if (nowSelected)
            state.selected.add(id);
        else
            state.selected.delete(id);
        cardElement.classList.toggle("batch-selected", nowSelected);
        const icon = cardElement.querySelector(".batch-card-check i");
        if (icon)
            icon.className = `fa ${nowSelected ? "fa-check-square-o" : "fa-square-o"}`;
        updateCharacterBatchToolbar(target);
    }
    function setAllCharacterBatchSelected(target, select) {
        const { list } = characterBatchElements(target);
        const state = characterBatchStates[target];
        list?.querySelectorAll("[data-batch-selectable='true']").forEach((cardElement) => {
            const id = cardElement.dataset.characterId || cardElement.dataset.galleryCharacterId || "";
            if (!id)
                return;
            if (select)
                state.selected.add(id);
            else
                state.selected.delete(id);
            cardElement.classList.toggle("batch-selected", select);
            const icon = cardElement.querySelector(".batch-card-check i");
            if (icon)
                icon.className = `fa ${select ? "fa-check-square-o" : "fa-square-o"}`;
        });
        updateCharacterBatchToolbar(target);
    }
    async function deleteSelectedCharacterBatch(target) {
        const state = characterBatchStates[target];
        const ids = [...state.selected];
        if (!ids.length) {
            notify(characterBatchText("common.batch.none_selected", "请先选择要删除的项目"), "error");
            return;
        }
        const confirmMessage = characterBatchText(target === "gallery" ? "common.batch.delete_confirm_gallery" : "common.batch.delete_confirm", target === "gallery"
            ? `确定要删除选中的 ${ids.length} 张公开角色卡吗？此操作不可恢复。`
            : `确定要删除选中的 ${ids.length} 张角色卡吗？此操作不可恢复。`);
        const confirmed = await window.TrpgDialog?.confirm({
            title: "批量删除",
            message: confirmMessage,
            confirmText: "删除",
            danger: true,
        });
        if (!confirmed)
            return;
        const deletedIds = new Set();
        const failures = [];
        for (const id of ids) {
            try {
                const url = target === "gallery"
                    ? `/api/character-gallery/${encodeURIComponent(id)}`
                    : `/api/characters/${encodeURIComponent(id)}`;
                const response = await TrpgApi.del(url);
                if (response.success)
                    deletedIds.add(id);
                else
                    failures.push(response.message || response.error || "删除失败");
            }
            catch (error) {
                failures.push(characterErrorMessage(error));
            }
        }
        state.mode = false;
        state.selected.clear();
        if (target === "gallery") {
            galleryCards = galleryCards.filter((card) => !deletedIds.has(card.id));
            renderCharacterGallery();
        }
        else {
            cards = cards.filter((card) => !deletedIds.has(card.id));
            if (!cards.some((card) => card.id === activeCardId))
                activeCardId = cards[0]?.id || "";
            render();
        }
        const deleted = deletedIds.size;
        if (failures.length === 0) {
            notify(characterBatchText("common.batch.deleted", `已删除 ${deleted} 项`, { count: deleted }), "success");
        }
        else {
            notify(`已删除 ${deleted} 项，${failures.length} 项失败`, "error");
        }
    }
    function bindCharacterBatchControls(target) {
        // 个人角色卡列表的批量管理已由页面外壳统一接管，这里只保留广场的绑定。
        if (target === "card" && unifiedListBridge())
            return;
        const { toggle, exitBtn, deleteBtn, selectAll } = characterBatchElements(target);
        toggle?.addEventListener("click", () => setCharacterBatchMode(target, !characterBatchStates[target].mode));
        exitBtn?.addEventListener("click", () => setCharacterBatchMode(target, false));
        deleteBtn?.addEventListener("click", () => { void deleteSelectedCharacterBatch(target); });
        selectAll?.addEventListener("change", () => setAllCharacterBatchSelected(target, selectAll.checked));
    }
    function openCharacterDetail(cardId) {
        const visibleCards = visibleCharacterCards();
        const card = visibleCards.find((item) => item.id === cardId) || visibleCards[0];
        if (!card)
            return;
        if (!supportsCard(card)) {
            // 不写入 activeCardId、不触发持久化、不展示任何只读卡面。
            const listView = byId("character-list-view");
            const detailPage = byId("character-detail-page");
            const empty = document.querySelector(".character-empty-state");
            if (listView)
                listView.hidden = true;
            if (detailPage)
                detailPage.hidden = false;
            if (empty)
                empty.hidden = true;
            const detail = byId("characterDetailView");
            if (detail) {
                detail.hidden = false;
                detail.innerHTML = renderCharacterDetail(card);
            }
            return;
        }
        const listView = byId("character-list-view");
        const detailPage = byId("character-detail-page");
        const detail = byId("characterDetailView");
        const empty = document.querySelector(".character-empty-state");
        if (!detail || !card)
            return;
        activeCardId = card.id;
        // 查看详情不触发保存，避免覆盖刚归档的卡或重复提交另存的英雄卡。
        if (listView)
            listView.hidden = true;
        if (detailPage)
            detailPage.hidden = false;
        if (empty)
            empty.hidden = true;
        detail.hidden = false;
        detail.innerHTML = renderCharacterDetail(card);
        document.querySelectorAll(".character-card").forEach((item) => item.classList.toggle("active", item.dataset.characterId === card.id));
        detail.querySelector("[data-character-edit-active]")?.addEventListener("click", () => openEditor(card));
    }
    function showCharacterList() {
        const listView = byId("character-list-view");
        const detailPage = byId("character-detail-page");
        const detail = byId("characterDetailView");
        const empty = document.querySelector(".character-empty-state");
        if (listView)
            listView.hidden = false;
        if (detailPage)
            detailPage.hidden = true;
        if (detail)
            detail.hidden = true;
        if (empty)
            empty.hidden = false;
        document.querySelectorAll(".character-card").forEach((item) => item.classList.remove("active"));
    }
    /** 统一角色卡列表使用的卡面摘要；规则集自己解释职业 / 居住地 / 简介。 */
    function describeCharacterCard(raw) {
        const card = createCharacterCard(cardInputFromSchema(raw));
        const bio = String(card.background.story || card.background.appearance || "").trim();
        return {
            tag: card.pulp ? PULP_PRESETS[card.pulp.level].name : "COC",
            name: card.name,
            avatar: card.avatar,
            subtitle: `${getOccupation(card).name} · ${card.residence || "未知居住地"}`,
            bio: bio || "一位初出茅庐的调查员。",
        };
    }
    /** 统一列表点击「详情 / 编辑」：先把卡并入本地列表，再复用原有详情与编辑器。 */
    async function openUnifiedCharacter(raw, mode) {
        if (initialLoad)
            await initialLoad.catch(() => undefined);
        const card = createCharacterCard(cardInputFromSchema(raw));
        cards = cards.some((item) => item.id === card.id)
            ? cards.map((item) => item.id === card.id ? card : item)
            : [card, ...cards];
        if (mode === "edit") {
            openEditor(card);
            return;
        }
        openCharacterDetail(card.id);
    }
    /** 统一列表的「新建」入口：与页面内按钮保持同一套登录与数量校验。 */
    async function createCharacterFromList(options) {
        // 从进房窗口切换规则集时，等目录和个人卡加载结束再校验数量并创建空白卡。
        if (initialLoad)
            await initialLoad.catch(() => undefined);
        if (!requireLoginForCharacterAction("创建角色卡"))
            return;
        if (!canCreateCharacterCard())
            return;
        const pulp = normalizePulp({ level: options?.profile, core: "STR", archetype: "", talents: [] });
        openEditor(undefined, pulp ? { initialPulp: pulp } : {});
    }
    function renderCharacterDetail(card, roomDiff) {
        if (!supportsCard(card)) {
            return `
                <header class="character-inspector-header">
                    <div><h3>${escapeHtml(card.name || "未命名角色卡")}</h3></div>
                </header>
                <div class="character-detail-dashboard">
                    <section class="character-detail-band" role="alert">
                        <h4>无法显示角色卡</h4>
                        <p>${escapeHtml(foreignCardMessage(card))}</p>
                        <p>为避免展示不可编辑的残缺界面，已阻止进入卡面。请加载对应规则集模块后重试。</p>
                    </section>
                </div>
            `;
        }
        return `
            <header class="character-inspector-header">
                <div>
                    <h3>${escapeHtml(card.name)}</h3>
                </div>
                <div class="character-inline-actions"><button type="button" data-character-edit-active>编辑角色卡</button></div>
            </header>
            <div class="character-detail-dashboard">
                ${renderCharacterBasicInfo(card)}
                <section class="character-detail-band">
                    <div class="character-detail-band-head">
                        <h4>属性</h4>
                        <div class="character-attribute-summary character-attribute-summary-inline">
                            <span>基础总和</span>
                            <strong>${calculateAttributeBaseTotal(card.attributes)}</strong>
                        </div>
                    </div>
                    <div class="character-attribute-grid">${ATTRIBUTE_KEYS.map((key) => renderAttributeChip(key, card.attributes[key], roomDiff?.attributes?.[key])).join("")}</div>
                </section>
                ${renderCharacterVitals(card, roomDiff)}
                ${renderCharacterStatusSection(card)}
                ${renderCharacterSkillSection(card, roomDiff)}
                ${renderCharacterWeaponsSection(card, roomDiff)}
                ${renderCharacterCombatSection(card)}
                ${renderCharacterPossessionsSection(card, roomDiff)}
                ${renderCharacterAssetsSection(card, roomDiff)}
                ${renderCharacterBackgroundSections(card)}
            </div>
        `;
    }
    /** 房间内临时值徽标：悬停可以看到「当前 X / 保存值 Y」。 */
    function roomTempBadge(entry) {
        if (!entry)
            return "";
        const saved = entry.saved === null || entry.saved === undefined ? "未保存" : entry.saved;
        const tip = `房间内临时：当前 ${entry.current} / 保存值 ${saved}`;
        return `<span class="room-temp-badge" title="${escapeHtml(tip)}" aria-label="${escapeHtml(tip)}">房间内临时</span>`;
    }
    function statCard(label, value, temp) {
        const className = temp ? "character-stat-card is-room-temp" : "character-stat-card";
        return `<div class="${className}"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}${roomTempBadge(temp)}</strong></div>`;
    }
    function renderCharacterBasicInfo(card) {
        const occupation = getOccupation(card);
        const fields = [
            ["姓名", card.name],
            ["绑定玩家", playerDisplayName(card.playerId)],
            ["时代", card.era],
            ["种族类型", card.background.raceType],
            ["职业", card.occupationName || occupation.name],
            ["年龄", card.age],
            ["性别", card.gender],
            ["现居地", card.residence],
            ["出生地", card.birthplace]
        ];
        if (card.pulp)
            fields.push(["规则模式", PULP_PRESETS[card.pulp.level].name], ["英雄类型", card.pulp.archetype], ["核心属性", ATTRIBUTE_LABELS[card.pulp.core]], ["英雄天赋", card.pulp.talents.join("、") || "暂无"]);
        return `
            <section class="character-detail-band">
                <h4>基础信息</h4>
                <div class="character-detail-info-grid">${fields.map(([label, value]) => statCard(label, value || "未填写")).join("")}</div>
            </section>
        `;
    }
    function renderCharacterVitals(card, roomDiff) {
        const fields = [
            ["生命值", `${card.currentHp} / ${card.maxHp}`, roomDiff?.vitals?.hp],
            ["理智值", `${card.currentSan} / ${card.initialSan} / ${card.maxSan}`, roomDiff?.vitals?.san],
            ["魔法值", `${card.currentMp} / ${card.maxMp}`, roomDiff?.vitals?.mp],
            ["幸运", card.attributes.LUC, null],
            ["移动速度", card.mov, null]
        ];
        return `
            <section class="character-detail-band character-detail-band-vitals">
                <h4>生命（HP）</h4>
                <div class="character-vital-grid">${fields.map(([label, value, temp]) => statCard(label, value, temp)).join("")}</div>
            </section>
        `;
    }
    function renderCharacterStatusSection(card) {
        return `
            <section class="character-detail-band">
                <h4>人物状态</h4>
                <div class="character-vital-grid">${statCard("当前状态", statusSummary(card.status))}</div>
            </section>
        `;
    }
    function renderCharacterSkillSection(card, roomDiff) {
        const rows = card.skills.map((skill) => {
            const occupationPoints = skill.occupationPoints || 0;
            const interestPoints = skill.interestPoints || 0;
            const growthPoints = skill.growthPoints || 0;
            const success = clampNumber(skill.value, 0, 99, skill.base);
            const temp = roomDiff?.skills?.[skill.name];
            return `
                <tr>
                    <td>${skill.occupation ? "是" : "否"}</td>
                    <td>${escapeHtml(skill.name)}</td>
                    <td>${skill.base}</td>
                    <td>${occupationPoints}</td>
                    <td>${interestPoints}</td>
                    ${card.pulp ? `<td>${skill.bonusPoints || 0}</td>` : ""}
                    <td>${growthPoints}</td>
                    <td>${success}${roomTempBadge(temp)}</td>
                    <td>${Math.floor(success / 2)}</td>
                    <td>${Math.floor(success / 5)}</td>
                </tr>
            `;
        }).join("");
        return `
            <section class="character-detail-band character-detail-band-wide">
                <h4>技能</h4>
                <div class="character-detail-table-shell">
                    <table class="character-detail-table">
                        <thead>
                            <tr>
                                <th>专职</th>
                                <th>技能名称</th>
                                <th>基础%</th>
                                <th>职业%</th>
                                <th>兴趣%</th>
                                ${card.pulp ? "<th>类型%</th>" : ""}
                                <th>成长%</th>
                                <th>成功率%</th>
                                <th>困难50%</th>
                                <th>噩梦20%</th>
                            </tr>
                        </thead>
                        <tbody>${rows || `<tr><td colspan="9">暂无技能</td></tr>`}</tbody>
                    </table>
                </div>
            </section>
        `;
    }
    function renderCharacterWeaponsSection(card, roomDiff) {
        const rows = card.weapons.map((weapon) => {
            const success = findSkillSuccessByWeaponSkill(weapon);
            const impale = weapon.impale === null ? "-" : weapon.impale ? "是" : "否";
            const temp = roomDiff?.weapons?.[weapon.name];
            return `
                <tr>
                    <td>${escapeHtml(weapon.name)}${roomTempBadge(temp)}</td>
                    <td>${escapeHtml(weapon.skill)}</td>
                    <td>${success}</td>
                    <td>${escapeHtml(weapon.damage)}</td>
                    <td>${escapeHtml(weapon.range)}</td>
                    <td>${impale}</td>
                    <td>${escapeHtml(weapon.attacks)}</td>
                    <td>${escapeHtml(weapon.ammo)}</td>
                    <td>${escapeHtml(weapon.malfunction)}</td>
                </tr>
            `;
        }).join("");
        return `
            <section class="character-detail-band character-detail-band-wide">
                <h4>武器</h4>
                <div class="character-detail-table-shell">
                    <table class="character-detail-table">
                        <thead>
                            <tr>
                                <th>武器名称</th>
                                <th>使用技能</th>
                                <th>成功率</th>
                                <th>伤害</th>
                                <th>射程</th>
                                <th>贯穿</th>
                                <th>次数</th>
                                <th>装弹量</th>
                                <th>故障率</th>
                            </tr>
                        </thead>
                        <tbody>${rows || `<tr><td colspan="9">暂无武器</td></tr>`}</tbody>
                    </table>
                </div>
            </section>
        `;
    }
    function renderCharacterCombatSection(card) {
        const fields = [
            ["伤害加值 DB", card.damageBonus],
            ["体格", card.build],
            ["护甲", card.armor],
            ["移动力", card.mov]
        ];
        return `
            <section class="character-detail-band">
                <h4>战斗</h4>
                <div class="character-vital-grid">${fields.map(([label, value]) => statCard(label, value)).join("")}</div>
            </section>
        `;
    }
    function renderCharacterPossessionsSection(card, roomDiff) {
        return `
            <section class="character-detail-band">
                <h4>物品与装备</h4>
                <div class="background-grid">${card.equipment.map((item) => renderEquipmentDetail(item, roomDiff?.items?.[item.name])).join("") || `<div class="background-note">未填写</div>`}</div>
            </section>
        `;
    }
    function renderCharacterAssetsSection(card, roomDiff) {
        const fields = [
            ["信用评级", card.creditRating, null],
            ["现金", card.assets.cash, roomDiff?.cash],
            ["消费水平", card.assets.spendingLevel, null]
        ];
        return `
            <section class="character-detail-band">
                <h4>资产</h4>
                <div class="character-vital-grid">${fields.map(([label, value, temp]) => statCard(label, value, temp)).join("")}</div>
                <div class="background-grid background-grid-single">${backgroundNote("资产", card.assets.assetsText)}</div>
            </section>
        `;
    }
    function renderCharacterBackgroundSections(card) {
        return `
            <section class="character-detail-band"><h4>克苏鲁神话</h4><div class="background-grid">${backgroundNote("魔法物品与典籍", card.background.arcaneTomes)}${backgroundNote("法术", card.background.spells)}${backgroundNote("第三类接触", card.background.encounters)}</div></section>
            <section class="character-detail-band"><h4>背景故事</h4><div class="background-grid">${backgroundNote("个人介绍", card.background.story)}${backgroundNote("形象描述", card.background.appearance)}${backgroundNote("思想与信念", card.background.ideology)}${backgroundNote("重要之人", card.background.significantPeople)}${backgroundNote("意义非凡之地", card.background.meaningfulLocations)}${backgroundNote("宝贵之物", card.background.treasuredPossessions)}${backgroundNote("特质", card.background.traits)}${backgroundNote("伤口与疤痕", card.background.injuriesScars)}${backgroundNote("精神症状", card.background.phobiasManias)}</div></section>
            <section class="character-detail-band"><h4>人际关系</h4><div class="background-grid">${card.relationships.map(renderRelationshipDetail).join("") || `<div class="background-note">暂无人际关系</div>`}</div></section>
            <section class="character-detail-band"><h4>经历过的模组</h4><div class="background-grid">${card.experiencedScenarios.map(renderExperiencedScenarioDetail).join("") || `<div class="background-note">暂无经历过的模组</div>`}</div></section>
        `;
    }
    function statusSummary(status) {
        const labels = [
            ["majorWound", "重伤"],
            ["unconscious", "昏迷"],
            ["dead", "死亡"],
            ["temporaryInsanity", "临时疯狂"],
            ["permanentInsanity", "永久疯狂"],
            ["indefiniteInsanity", "不定期疯狂"]
        ];
        const active = labels.filter(([key]) => status[key]).map(([, label]) => label);
        return active.length ? active.join("、") : "正常";
    }
    function renderAttributeChip(key, value, temp) {
        const derived = calculateAttributeDisplayValues(value);
        const className = temp ? "attribute-chip is-room-temp" : "attribute-chip";
        return `<div class="${className}"><span>${ATTRIBUTE_LABELS[key]} (${key})</span><strong>${value}${roomTempBadge(temp)}</strong><small>半 ${derived.half} / 比 ${derived.ratio}</small></div>`;
    }
    function renderEquipmentDetail(item, temp) {
        const details = [`数量 ${item.quantity}`, `重量 ${item.weight} kg`, item.notes || ""].filter(Boolean).join("；");
        return backgroundNote(item.name || "未命名物品", details, temp);
    }
    function backgroundNote(label, value, temp) {
        const className = temp ? "background-note is-room-temp" : "background-note";
        return `<div class="${className}"><strong>${escapeHtml(label)}${roomTempBadge(temp)}</strong><p>${escapeHtml(value || "未填写")}</p></div>`;
    }
    function renderRelationshipDetail(item) {
        const parts = [item.description, item.player ? `玩家：${item.player}` : ""].filter(Boolean).join("；");
        return backgroundNote(item.name || "未命名关系", parts);
    }
    function renderExperiencedScenarioDetail(item) {
        const lines = [item.name || "未命名模组"];
        const sanLine = item.sanChange || item.san_change || "";
        const otherLine = item.otherChanges || item.other_changes || "";
        if (item.experience && item.experience !== [sanLine, otherLine].filter(Boolean).join("；"))
            lines.push(item.experience);
        if (sanLine)
            lines.push(sanLine);
        if (otherLine)
            lines.push(otherLine);
        const name = escapeHtml(lines.shift() || "");
        const body = lines.filter(Boolean).map((part) => escapeHtml(part || "")).join("<br>");
        return `<div class="background-note"><strong>${name}</strong><p>${body || "未填写"}</p></div>`;
    }
    async function deleteCard(id) {
        const card = cards.find((item) => item.id === id);
        if (!card)
            return;
        const confirmed = await window.TrpgDialog?.confirm({
            title: "删除角色卡",
            message: `确定要删除角色卡“${card.name || "未命名角色卡"}”吗？此操作不可恢复。`,
            confirmText: "删除",
            danger: true,
        });
        if (!confirmed)
            return;
        try {
            const response = await TrpgApi.del(`/api/characters/${encodeURIComponent(id)}`);
            if (!response.success) {
                notify(response.message || response.error || "删除角色卡失败", "error");
                return;
            }
            cards = cards.filter((item) => item.id !== id);
            activeCardId = cards[0]?.id || "";
            render();
            notify("角色卡已删除", "success");
        }
        catch (error) {
            notify(`删除角色卡失败：${characterErrorMessage(error)}`, "error");
        }
    }
    function formatEquipment(equipment) {
        return equipment.map((item) => `${item.name}:${item.quantity}:${item.weight}:${item.notes || ""}`).join("；");
    }
    function parseEquipment(raw) {
        return raw.split(/[;\n；]+/).map((line) => line.trim()).filter(Boolean).map((line) => {
            const [name, quantity, weight, notes] = line.split(/[:：]/).map((part) => part.trim());
            return { name: name || "未命名装备", quantity: clampNumber(quantity, 1, 999, 1), weight: Math.max(0, Number(weight) || 0), volume: 0, notes: notes || "" };
        });
    }
    function readEditorCreditRating() {
        return clampNumber(readSkillCreditRating(), 0, 99, 0);
    }
    function readSkillCreditRating() {
        const body = byId("characterSkillTableBody");
        if (!body)
            return 0;
        const row = body.querySelector('tr[data-skill-key="creditRating"]');
        if (!row)
            return 0;
        return clampNumber(row.querySelector("[data-skill-success]")?.textContent, 0, 99, 0);
    }
    function syncEditorCreditRating() {
        setInputValue("characterCreditRating", readEditorCreditRating());
    }
    function readEditorAssets() {
        return {
            cash: clampNumber(getInputValue("characterCash"), 0, 999999, 0),
            spendingLevel: clampNumber(getInputValue("characterSpendingLevel"), 0, 999999, 0),
            assetsText: getInputValue("characterAssets")
        };
    }
    function createRelationshipRow(item = {}, index = 0) {
        const suffix = index === 0 ? "" : `-${index}`;
        return `
            <div class="character-repeatable-row" data-companion-row>
                <input type="text" class="form-control" id="characterCompanionRole${suffix}" data-companion-role placeholder="角色" value="${escapeHtml(item.name || "")}">
                <input type="text" class="form-control" id="characterCompanionRelationship${suffix}" data-companion-relationship placeholder="关系" value="${escapeHtml(item.description || "")}">
                <input type="text" class="form-control" id="characterCompanionPlayer${suffix}" data-companion-player placeholder="玩家" value="${escapeHtml(item.player || "")}">
                <button type="button" class="character-icon-button" data-remove-companion title="删除人际关系" aria-label="删除人际关系">
                    <i class="fa fa-trash" aria-hidden="true"></i>
                </button>
            </div>
        `;
    }
    function hydrateRelationshipRows(relationships = []) {
        const list = byId("characterCompanionList");
        if (!list)
            return;
        const rows = relationships.length ? relationships : [{}];
        list.innerHTML = rows.map((item, index) => createRelationshipRow(item, index)).join("");
    }
    function addRelationshipRow(item = {}) {
        const list = byId("characterCompanionList");
        if (!list)
            return;
        list.insertAdjacentHTML("beforeend", createRelationshipRow(item, list.querySelectorAll("[data-companion-row]").length));
    }
    function handleRelationshipRowClick(event) {
        const button = event.target.closest("[data-remove-companion]");
        if (!button)
            return;
        const list = byId("characterCompanionList");
        const row = button.closest("[data-companion-row]");
        if (!list || !row)
            return;
        if (list.querySelectorAll("[data-companion-row]").length <= 1) {
            row.querySelectorAll("input").forEach((input) => { input.value = ""; });
            return;
        }
        row.remove();
    }
    function readRelationshipRows() {
        const list = byId("characterCompanionList");
        if (!list)
            return [];
        return Array.from(list.querySelectorAll("[data-companion-row]")).map((row) => {
            const name = row.querySelector("[data-companion-role]")?.value.trim() || "";
            const description = row.querySelector("[data-companion-relationship]")?.value.trim() || "";
            const player = row.querySelector("[data-companion-player]")?.value.trim() || "";
            return { name, description, player };
        }).filter((item) => item.name || item.description || item.player);
    }
    function createExperiencedScenarioRow(item = {}, index = 0) {
        const suffix = index === 0 ? "" : `-${index}`;
        return `
            <div class="character-repeatable-row character-scenario-row" data-scenario-row>
                <input type="text" class="form-control" id="characterScenarioName${suffix}" data-scenario-name placeholder="模组" value="${escapeHtml(item.name || "")}">
                <textarea class="form-control character-medium-textarea" id="characterScenarioExperience${suffix}" data-scenario-experience rows="2" placeholder="经历">${escapeHtml(item.experience || "")}</textarea>
                <button type="button" class="character-icon-button" data-remove-scenario title="删除经历过的模组" aria-label="删除经历过的模组">
                    <i class="fa fa-trash" aria-hidden="true"></i>
                </button>
            </div>
        `;
    }
    const originalScenarios = new WeakMap();
    function hydrateExperiencedScenarioRows(scenarios = []) {
        const list = byId("characterScenarioList");
        if (!list)
            return;
        const rows = scenarios.length ? scenarios : [{}];
        list.innerHTML = rows.map((item, index) => createExperiencedScenarioRow(item, index)).join("");
        list.querySelectorAll("[data-scenario-row]").forEach((row, i) => {
            if (scenarios[i])
                originalScenarios.set(row, scenarios[i]);
        });
    }
    function addExperiencedScenarioRow(item = {}) {
        const list = byId("characterScenarioList");
        if (!list)
            return;
        list.insertAdjacentHTML("beforeend", createExperiencedScenarioRow(item, list.querySelectorAll("[data-scenario-row]").length));
    }
    function handleExperiencedScenarioRowClick(event) {
        const button = event.target.closest("[data-remove-scenario]");
        if (!button)
            return;
        const list = byId("characterScenarioList");
        const row = button.closest("[data-scenario-row]");
        if (!list || !row)
            return;
        originalScenarios.delete(row);
        if (list.querySelectorAll("[data-scenario-row]").length <= 1) {
            row.querySelectorAll("input, textarea").forEach((input) => { input.value = ""; });
            return;
        }
        row.remove();
    }
    function readExperiencedScenarioRows() {
        const list = byId("characterScenarioList");
        if (!list)
            return [];
        return Array.from(list.querySelectorAll("[data-scenario-row]")).map((row) => {
            const name = row.querySelector("[data-scenario-name]")?.value.trim() || "";
            const experience = row.querySelector("[data-scenario-experience]")?.value.trim() || "";
            const original = originalScenarios.get(row);
            return { ...original, name, experience };
        }).filter((item) => item.name || item.experience);
    }
    function isRecord(value) {
        return Boolean(value && typeof value === "object" && !Array.isArray(value));
    }
    function stringField(value, fallback = "") {
        return value === undefined || value === null ? fallback : String(value);
    }
    function recordField(value) {
        return isRecord(value) ? value : {};
    }
    function jsonArrayField(value) {
        if (Array.isArray(value))
            return value.filter(isRecord);
        if (typeof value !== "string" || !value.trim())
            return [];
        try {
            const parsed = JSON.parse(value);
            return Array.isArray(parsed) ? parsed.filter(isRecord) : [];
        }
        catch {
            return [];
        }
    }
    function jsonArrayText(items) {
        return JSON.stringify(items);
    }
    function testAttribute(attributes, upperKey, lowerKey, fallback = 50) {
        return clampNumber(attributes[upperKey] ?? attributes[lowerKey], 1, 99, fallback);
    }
    function equipmentToItemsText(equipment) {
        return equipment.map((item) => {
            const base = `${item.name} x${Math.max(1, item.quantity)}`;
            return item.notes ? `${base}：${item.notes}` : base;
        }).join("\n");
    }
    function skillGroupKey(skill) {
        return TEST_CHARACTER_CATEGORY_GROUPS[String(skill.category || "")] || "other";
    }
    function convertCardToTestCharacterJson(card) {
        const skillGroups = Object.keys(TEST_CHARACTER_SKILL_GROUPS).reduce((groups, group) => {
            groups[group] = [];
            return groups;
        }, {});
        card.skills.forEach((skill) => {
            const group = skillGroups[skillGroupKey(skill)] ?? skillGroups.other;
            group.push({
                name: skill.name,
                base: skill.base,
                job: skill.occupationPoints || 0,
                interest: skill.interestPoints || 0,
                ...(card.pulp && skill.bonusPoints ? { bonusPoints: skill.bonusPoints } : {}),
                growth: skill.growthPoints || 0,
                isProfessional: Boolean(skill.isProfessional ?? skill.occupation ?? skill.checked)
            });
        });
        return {
            id: card.id,
            ...(card.pulp ? { pulp: card.pulp, rulesetId: RULESET_ID } : {}),
            name: card.name,
            playerName: playerDisplayName(card.playerId),
            playerId: card.playerId,
            time: card.era,
            job: card.occupationName,
            age: String(card.age),
            gender: card.gender,
            location: card.residence,
            hometown: card.birthplace,
            attributes: {
                str: card.attributes.STR,
                dex: card.attributes.DEX,
                con: card.attributes.CON,
                app: card.attributes.APP,
                pow: card.attributes.POW,
                siz: card.attributes.SIZ,
                edu: card.attributes.EDU,
                int: card.attributes.INT,
                luc: card.attributes.LUC
            },
            deriveAttributes: {
                sanity: { current: String(card.currentSan), start: String(card.initialSan), max: String(card.maxSan) },
                hp: { current: String(card.currentHp), max: String(card.maxHp) },
                mp: { current: String(card.currentMp), max: String(card.maxMp) }
            },
            battleAttributes: {
                db: card.damageBonus,
                build: String(card.build),
                mov: String(card.mov),
                movNote: "",
                armor: String(card.armor)
            },
            characterStatus: {
                bodyStates: {
                    [TEST_CHARACTER_BODY_STATUS.majorWound]: card.status.majorWound,
                    [TEST_CHARACTER_BODY_STATUS.unconscious]: card.status.unconscious,
                    [TEST_CHARACTER_BODY_STATUS.dead]: card.status.dead
                },
                mentalStates: {
                    [TEST_CHARACTER_MENTAL_STATUS.indefiniteInsanity]: card.status.indefiniteInsanity,
                    [TEST_CHARACTER_MENTAL_STATUS.permanentInsanity]: card.status.permanentInsanity,
                    [TEST_CHARACTER_MENTAL_STATUS.temporaryInsanity]: card.status.temporaryInsanity
                }
            },
            pointValues: {},
            proSkills: [],
            skillPoints: [],
            weapons: card.weapons.map((weapon) => ({
                name: weapon.name || "",
                skill: weapon.skill || "",
                damage: weapon.damage || "",
                range: weapon.range || "",
                round: weapon.attacks || "",
                tho: "",
                num: "",
                err: "",
                weight: weapon.weight || "",
                note: weapon.note || ""
            })),
            stories: {
                app: card.background.appearance,
                belief: card.background.ideology,
                IPerson: card.background.significantPeople,
                IPlace: card.background.meaningfulLocations,
                IItem: card.background.treasuredPossessions,
                trait: card.background.traits,
                scar: card.background.injuriesScars,
                mad: card.background.phobiasManias,
                desc: card.background.story
            },
            assets: {
                cash: String(card.assets.cash),
                consumption: String(card.assets.spendingLevel),
                assets: card.assets.assetsText,
                items: equipmentToItemsText(card.equipment),
                magicItems: card.background.arcaneTomes,
                magics: card.background.spells,
                touches: card.background.encounters
            },
            experiencedModules: jsonArrayText(card.experiencedScenarios.map((item) => ({ name: item.name, experience: item.experience, san_change: item.sanChange || item.san_change, other_changes: item.otherChanges || item.other_changes }))),
            friends: jsonArrayText(card.relationships.map((item) => ({ character: item.name, relationship: item.description, player: item.player }))),
            skillGroups,
            isEditable: true,
            createdAt: card.createdAt,
            updatedAt: card.updatedAt
        };
    }
    function convertTestCharacterJsonToCardInput(payload) {
        const pulp = normalizePulp(payload.pulp);
        const attributes = recordField(payload.attributes);
        const derived = recordField(payload.deriveAttributes);
        const sanity = recordField(derived.sanity);
        const hp = recordField(derived.hp);
        const mp = recordField(derived.mp);
        const battle = recordField(payload.battleAttributes);
        const characterStatus = recordField(payload.characterStatus);
        const bodyStates = recordField(characterStatus.bodyStates);
        const mentalStates = recordField(characterStatus.mentalStates);
        const stories = recordField(payload.stories);
        const assets = recordField(payload.assets);
        const age = clampNumber(payload.age, 15, 99, 25);
        const skillOccurrences = new Map();
        const skills = Object.entries(recordField(payload.skillGroups)).flatMap(([group, items]) => {
            if (!Array.isArray(items))
                return [];
            return items.filter(isRecord).map((item, index) => {
                const importedBase = clampNumber(item.base, 0, 99, 0);
                const occupationPoints = clampNumber(item.job, 0, 99, 0);
                const interestPoints = clampNumber(item.interest, 0, 99, 0);
                const growthPoints = clampNumber(item.growth, 0, 99, 0);
                const name = stringField(item.name, "未命名技能");
                const skillKey = skillKeyByName(name, stringField(item.key || item.id || item.skillKey || `${slugify(name)}-${index}`));
                const occurrence = (skillOccurrences.get(skillKey) || 0) + 1;
                skillOccurrences.set(skillKey, occurrence);
                // 导入时以角色卡中的基础值为主；缺失时才回退到目录默认值。
                const hasImportedBase = item.base !== undefined && item.base !== null && item.base !== "";
                const base = hasImportedBase ? importedBase : clampNumber(item.base, 0, 99, skillBaseByKey(skillKey, group));
                const bonusPoints = pulp ? clampNumber(item.bonusPoints, 0, 99, 0) : 0;
                const total = base + occupationPoints + interestPoints + bonusPoints + growthPoints;
                const value = clampNumber(bonusPoints ? total : item.value, 0, 99, total);
                const skill = {
                    id: occurrence === 1 ? skillKey : `${skillKey}__${occurrence}`,
                    skillKey,
                    name,
                    base,
                    value,
                    category: stringField(item.category || TEST_CHARACTER_SKILL_GROUPS[group] || skillCategoryByKey(skillKey)),
                    checked: Boolean(item.checked ?? item.isProfessional),
                    occupation: Boolean(item.isProfessional),
                    isProfessional: Boolean(item.isProfessional),
                    occupationPoints,
                    interestPoints,
                    ...(bonusPoints ? { bonusPoints } : {}),
                    growthPoints
                };
                const specialtyKey = stringField(item.specialtyKey);
                if (specialtyKey)
                    skill.specialtyKey = specialtyKey;
                return skill;
            });
        });
        return {
            ...(pulp ? { pulp } : {}),
            name: stringField(payload.name, "导入角色卡"),
            playerId: stringField(payload.playerId || payload.playerName),
            era: stringField(payload.time, "1920s"),
            gender: stringField(payload.gender),
            age,
            occupationName: stringField(payload.job),
            residence: stringField(payload.location),
            birthplace: stringField(payload.hometown),
            attributes: {
                STR: testAttribute(attributes, "STR", "str"),
                DEX: testAttribute(attributes, "DEX", "dex"),
                CON: testAttribute(attributes, "CON", "con"),
                APP: testAttribute(attributes, "APP", "app"),
                POW: testAttribute(attributes, "POW", "pow"),
                SIZ: testAttribute(attributes, "SIZ", "siz"),
                EDU: testAttribute(attributes, "EDU", "edu"),
                INT: testAttribute(attributes, "INT", "int"),
                LUC: clampNumber(attributes.LUC ?? attributes.luc, 0, 99, 50),
                AGE: age
            },
            maxHp: clampNumber(hp.max, 0, 999, 0),
            currentHp: clampNumber(hp.current, 0, 999, 0),
            maxSan: clampNumber(sanity.max, 0, 999, 99),
            initialSan: clampNumber(sanity.start, 0, 999, 0),
            currentSan: clampNumber(sanity.current, 0, 999, 0),
            maxMp: clampNumber(mp.max, 0, 999, 0),
            currentMp: clampNumber(mp.current, 0, 999, 0),
            magicPoints: clampNumber(mp.current, 0, 999, 0),
            damageBonus: stringField(battle.db),
            build: clampNumber(battle.build, -2, 99, 0),
            mov: clampNumber(battle.mov, 0, 99, 0),
            armor: clampNumber(battle.armor, 0, 99, 0),
            status: {
                majorWound: Boolean(bodyStates[TEST_CHARACTER_BODY_STATUS.majorWound]),
                unconscious: Boolean(bodyStates[TEST_CHARACTER_BODY_STATUS.unconscious]),
                dead: Boolean(bodyStates[TEST_CHARACTER_BODY_STATUS.dead]),
                indefiniteInsanity: Boolean(mentalStates[TEST_CHARACTER_MENTAL_STATUS.indefiniteInsanity]),
                permanentInsanity: Boolean(mentalStates[TEST_CHARACTER_MENTAL_STATUS.permanentInsanity]),
                temporaryInsanity: Boolean(mentalStates[TEST_CHARACTER_MENTAL_STATUS.temporaryInsanity])
            },
            skills,
            weapons: (payload.weapons || []).filter(isRecord).map((weapon) => ({
                name: stringField(weapon.name),
                skill: stringField(weapon.skill),
                skillKey: skillKeyByName(stringField(weapon.skill), stringField(weapon.skillKey)),
                specialtyKey: "",
                damage: stringField(weapon.damage),
                range: stringField(weapon.range),
                impale: typeof weapon.impale === "boolean" ? weapon.impale : null,
                attacks: stringField(weapon.attacks || weapon.round),
                ammo: stringField(weapon.ammo || weapon.num),
                malfunction: stringField(weapon.malfunction || weapon.err),
                weight: stringField(weapon.weight),
                note: stringField(weapon.note)
            })),
            equipment: parseEquipment(stringField(assets.items)),
            assets: {
                cash: clampNumber(assets.cash, 0, 999999, 0),
                spendingLevel: clampNumber(assets.consumption, 0, 999999, 0),
                assetsText: stringField(assets.assets)
            },
            background: {
                appearance: stringField(stories.app),
                ideology: stringField(stories.belief),
                significantPeople: stringField(stories.IPerson),
                meaningfulLocations: stringField(stories.IPlace),
                treasuredPossessions: stringField(stories.IItem),
                traits: stringField(stories.trait),
                injuriesScars: stringField(stories.scar),
                phobiasManias: stringField(stories.mad),
                story: stringField(stories.desc),
                arcaneTomes: stringField(assets.magicItems),
                spells: stringField(assets.magics),
                encounters: stringField(assets.touches),
                education: "",
                raceType: "人类"
            },
            relationships: jsonArrayField(payload.friends).map((item) => ({
                name: stringField(item.character),
                description: stringField(item.relationship),
                player: stringField(item.player)
            })),
            experiencedScenarios: jsonArrayField(payload.experiencedModules).map((item) => ({
                name: stringField(item.name),
                experience: stringField(item.experience),
                room_id: stringField(item.room_id),
                sanChange: stringField(item.san_change || item.sanChange),
                otherChanges: stringField(item.other_changes || item.otherChanges)
            })),
            ...(payload.rulesetId ? { rulesetId: normalizeRulesetId(payload.rulesetId) } : {}),
            ...(payload.createdAt ? { createdAt: payload.createdAt } : {}),
            ...(payload.updatedAt ? { updatedAt: payload.updatedAt } : {})
        };
    }
    function isTestCharacterJsonPayload(value) {
        return isRecord(value) && ["deriveAttributes", "battleAttributes", "characterStatus", "skillGroups", "stories", "friends", "experiencedModules"].some((key) => key in value);
    }
    /** 站内角色卡 JSON 的格式 id：后端核心解析通道，支持分享串与旧版 JSON。 */
    const CORE_IMPORT_FORMAT_ID = "json";
    const MAX_IMPORT_FILE_BYTES = 8 * 1024 * 1024;
    const PDF_PREVIEW_FORMAT = {
        id: "pdf-1920s", label: "角色卡 PDF · 1920s / 现代", suffixes: [".pdf"]
    };
    const MAX_PDF_PREVIEW_BYTES = 16 * 1024 * 1024;
    async function previewCharacterPdf(file) {
        if (!file.name.toLowerCase().endsWith(".pdf"))
            throw new Error("请选择 .pdf 文件。");
        if (!file.size)
            throw new Error("文件为空，请选用已填写的角色卡 PDF。");
        if (file.size > MAX_PDF_PREVIEW_BYTES)
            throw new Error("PDF 文件不能超过 16 MiB。");
        const form = new FormData();
        form.append("file", file);
        const response = await TrpgApi.post("/api/characters/import-pdf-preview", form);
        const draft = response?.data;
        if (!response?.success || !draft?.character?.attributes || draft.character.pulp || !supportsCard(draft.character)
            || !(draft.recognized > 0) || !Array.isArray(draft.warnings)) {
            throw new Error(response?.message || response?.error || "未识别到有效表单，请检查模板和填写内容。");
        }
        if (initialLoad)
            await initialLoad.catch(() => undefined);
        return draft;
    }
    let characterImportFormats = null;
    let characterImportFormatsLoad = null;
    let pendingImportSelection = null;
    function characterImportText(key, fallback, values = {}) {
        return window.TrpgI18n?.t(key, fallback, values) || fallback;
    }
    /** 拉一次格式列表并缓存；失败时清缓存，下次打开弹窗可重试。 */
    async function loadCharacterImportFormats() {
        if (characterImportFormats)
            return characterImportFormats;
        if (characterImportFormatsLoad)
            return characterImportFormatsLoad;
        const loading = (async () => {
            const response = await TrpgApi.get("/api/character-import/formats");
            if (!response.success || !Array.isArray(response.data)) {
                throw new Error(response.message || response.error || "接口未返回导入格式");
            }
            const entries = response.data
                .filter((entry) => entry && Array.isArray(entry.formats) && entry.formats.length > 0)
                .map((entry) => ({
                ruleset_id: String(entry.ruleset_id || ""),
                ruleset_label: String(entry.ruleset_label || entry.ruleset_id || ""),
                formats: entry.formats.map((format) => ({
                    id: String(format.id || ""),
                    label: String(format.label || format.id || ""),
                    suffixes: Array.isArray(format.suffixes) ? format.suffixes.map((item) => String(item || "")) : []
                })),
                // 缺失时按「可用」处理：老后端没有这两个字段，行为保持原样。
                available: entry.available !== false,
                unavailable_reason: String(entry.unavailable_reason || "")
            }));
            // PDF 只生成草稿，不走会直接保存角色卡的通用格式接口。
            const coc7 = entries.find((entry) => entry.ruleset_id === RULESET_ID);
            if (coc7?.available)
                coc7.formats.push(PDF_PREVIEW_FORMAT);
            characterImportFormats = entries;
            return entries;
        })();
        characterImportFormatsLoad = loading;
        try {
            return await loading;
        }
        catch (error) {
            characterImportFormats = null;
            throw error;
        }
        finally {
            characterImportFormatsLoad = null;
        }
    }
    /** 当前选中的格式声明；找不到时回退到站内 JSON。 */
    function resolveCharacterImportFormat(entries, selection) {
        const ruleset = entries.find((entry) => entry.ruleset_id === selection.ruleset);
        if (!ruleset)
            return null;
        return ruleset.formats.find((format) => format.id === selection.format) || ruleset.formats[0] || null;
    }
    /** 导入成功后的统一收尾：并入列表、选中、打开卡面、提示（可顺带发布到广场）。 */
    async function applyImportedCharacter(imported, options = {}) {
        cards = [imported, ...cards.filter((item) => item.id !== imported.id)];
        activeCardId = imported.id;
        renderList();
        openCharacterDetail(activeCardId);
        const overLimit = collectOverLimitSkillNames(imported);
        if (overLimit.length) {
            notify(characterImportText("character.import.over_limit", "导入的角色卡中以下技能基础值超过设定上限，已按导入值保留：{names}", { names: overLimit.join("、") }), "info");
        }
        if (!options.publish) {
            notify(options.renamed
                ? characterImportText("character.import.done_renamed", "已导入角色卡「{name}」（重名已自动改名）", { name: imported.name })
                : characterImportText("character.import.done", "已导入角色卡「{name}」", { name: imported.name }), "success");
            return true;
        }
        const publishError = await publishImportedCharacter(imported);
        if (publishError) {
            notify(characterImportText("character.import.publish_failed", "角色卡「{name}」已导入，但发布到角色卡广场失败：{error}", { name: imported.name, error: publishError }), "warning");
            return true;
        }
        notify(characterImportText("character.import.published", "已导入并发布角色卡「{name}」", { name: imported.name }), "success");
        window.switchMainTab?.("character-gallery");
        void loadCharacterGallery();
        return true;
    }
    /** 把刚导入的卡发布到广场；成功返回空串，失败返回可读原因。 */
    async function publishImportedCharacter(card) {
        try {
            const response = await TrpgApi.post("/api/character-gallery", card);
            if (response.success)
                return "";
            return response.message || response.error || "服务端未接受发布请求";
        }
        catch (error) {
            return characterErrorMessage(error);
        }
    }
    /** 把 JSON 文本或 zlib + base64 分享串交给后端解析，成功则生成一张新角色卡。 */
    async function importCharacterText(text, options = {}) {
        const payload = text.trim();
        if (!payload) {
            notify(characterImportText("character.import.text_required", "请先选择角色卡文件，或粘贴分享文本串 / JSON。"), "warning");
            return false;
        }
        try {
            const response = await TrpgApi.post("/api/characters/import", {
                payload,
                format: CORE_IMPORT_FORMAT_ID,
                mode: "auto"
            });
            const result = response.success ? response.data : null;
            const importedRaw = result?.character;
            const imported = importedRaw
                ? createCharacterCard(cardInputFromSchema(importedRaw))
                : undefined;
            if (!imported?.id) {
                notify(characterImportText("character.import.failed", "导入角色卡失败：{error}", { error: response.message || response.error || "服务端返回的数据不完整" }), "error");
                return false;
            }
            return await applyImportedCharacter(imported, { renamed: result?.renamed, publish: options.publish });
        }
        catch (error) {
            notify(characterImportText("character.import.failed", "导入角色卡失败：{error}", { error: characterErrorMessage(error) }), "error");
            return false;
        }
    }
    /** multipart 上传：文件 + 显式 ruleset / format，二进制格式（如 CoC7 Excel）只能走这条路。 */
    async function importCharacterFile(file, selection) {
        const form = new FormData();
        form.append("file", file);
        if (selection.ruleset)
            form.append("ruleset", selection.ruleset);
        if (selection.format)
            form.append("format", selection.format);
        form.append("mode", "auto");
        try {
            const response = await TrpgApi.post("/api/characters/import", form);
            const result = response.success ? response.data : null;
            const importedRaw = result?.character;
            const imported = importedRaw
                ? createCharacterCard(cardInputFromSchema(importedRaw))
                : undefined;
            if (!imported?.id) {
                notify(characterImportText("character.import.failed", "导入角色卡失败：{error}", {
                    error: response.message || response.error || "服务端返回的数据不完整"
                }), "error");
                return false;
            }
            return await applyImportedCharacter(imported, { renamed: result?.renamed, publish: selection.publish });
        }
        catch (error) {
            notify(characterImportText("character.import.failed", "导入角色卡失败：{error}", { error: characterErrorMessage(error) }), "error");
            return false;
        }
    }
    async function importCharacterFiles(event) {
        const input = event.target;
        const files = Array.from(input?.files || []);
        const selection = pendingImportSelection;
        pendingImportSelection = null;
        if (!selection)
            return;
        try {
            for (const file of files) {
                if (file.size > MAX_IMPORT_FILE_BYTES) {
                    notify(characterImportText("character.import.file_too_large", "文件 {name} 超过 8MB 导入上限", { name: file.name }), "error");
                    continue;
                }
                if (file.name.toLowerCase().endsWith(".pdf")) {
                    notify("请在导入窗口选择「角色卡 PDF」格式，核对后再保存。", "warning");
                    continue;
                }
                await importCharacterFile(file, selection);
            }
        }
        finally {
            if (input)
                input.value = "";
        }
    }
    /**
     * 导入弹窗：先选规则集与格式，再选文件（accept 跟格式的 suffixes 走），
     * 或在站内 JSON 格式下直接粘贴分享文本。表单 id 带 `characterImport` 前缀，
     * 避免与页面里的其它同名元素（如导出/设置表单）撞车。
     */
    function openCharacterImportDialog(options = {}) {
        if (!canCreateCharacterCard())
            return;
        const modalElement = document.createElement("div");
        modalElement.className = "modal fade";
        modalElement.innerHTML = `
            <div class="modal-dialog modal-dialog-centered modal-lg"><div class="modal-content">
                <div class="modal-header">
                    <h5 class="modal-title">${escapeHtml(characterImportText("character.import.title", "导入角色卡"))}</h5>
                    <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
                </div>
                <div class="modal-body">
                    <p class="text-muted small" data-direct-import>${escapeHtml(characterImportText("character.import.hint", "导入会创建一张新的角色卡，归当前账号所有，不会覆盖或修改已有角色卡；重名时会自动追加序号。"))}</p>
                    <div class="alert alert-warning" data-import-formats-error hidden></div>
                    <div class="alert alert-secondary" data-import-unavailable hidden></div>
                    <div class="row g-3 mb-3">
                        <div class="col-md-5">
                            <label class="form-label" for="characterImportRulesetSelect">${escapeHtml(characterImportText("character.import.ruleset", "规则集"))}</label>
                            <select class="form-select" id="characterImportRulesetSelect" data-import-ruleset></select>
                        </div>
                        <div class="col-md-7">
                            <label class="form-label" for="characterImportFormatSelect">${escapeHtml(characterImportText("character.import.format", "格式"))}</label>
                            <select class="form-select" id="characterImportFormatSelect" data-import-format></select>
                        </div>
                    </div>
                    <div class="character-pdf-review" data-import-pdf-hint hidden>
                        <strong>CoC7 · 1920s 可填写表单 / 现代调查员打印稿</strong>
                        <p class="mb-1">支持已填写的对应模板，最多 16 MiB。现代扫描件需要服务器安装离线识别组件。请逐项核对数值，手写、歪斜或模糊的内容可能漏读。</p>
                        <p class="mb-0">选择后会将文件上传到本站服务器解析。预览不会保存角色卡或发布到广场。请先移除不想上传的个人信息，核对后再手动保存新卡。</p>
                    </div>
                    <input type="file" id="characterImportPdf" accept=".pdf" hidden>
                    <div class="mb-3">
                        <button type="button" class="btn btn-primary" data-import-action="file" disabled>
                            <i class="fa fa-file-import" aria-hidden="true"></i> <span data-import-file-label>${escapeHtml(characterImportText("character.import.pick_file", "选择文件"))}</span>
                        </button>
                        <button type="button" class="btn btn-outline-secondary" data-import-action="pdf" hidden>使用角色卡 PDF</button>
                        <div class="form-text" data-import-accept-hint></div>
                        <div class="alert alert-warning mt-2" role="alert" data-import-pdf-error hidden></div>
                    </div>
                    <div data-import-text-block>
                        <label class="form-label">${escapeHtml(characterImportText("character.import.text_label", "或粘贴分享文本串 / JSON"))}</label>
                        <textarea class="form-control font-monospace" data-import-text rows="5"
                            placeholder="eNrl... 开头的分享文本串，或完整的角色卡 JSON"></textarea>
                        <div class="d-flex justify-content-end mt-2">
                            <button type="button" class="btn btn-outline-primary" data-import-action="text">${escapeHtml(characterImportText("character.import.text_submit", "导入文本"))}</button>
                        </div>
                    </div>
                    <div class="form-check mt-3" data-direct-import>
                        <input class="form-check-input" type="checkbox" value="" id="characterImportPublish" data-import-publish>
                        <label class="form-check-label" for="characterImportPublish">${escapeHtml(characterImportText("character.import.publish", "导入后同时发布到角色卡广场"))}</label>
                    </div>
                    <p class="text-muted small mt-3 mb-0" data-direct-import>${escapeHtml(characterImportText("character.import.file_hint", "单个文件上限 8MB；站内 JSON 格式还支持导出生成的 JSON 文件与 zlib+base64 分享串。"))}</p>
                </div>
            </div></div>`;
        document.body.appendChild(modalElement);
        const instance = typeof bootstrap !== "undefined" ? new bootstrap.Modal(modalElement) : null;
        modalElement.addEventListener("hidden.bs.modal", () => modalElement.remove());
        const rulesetSelect = modalElement.querySelector("[data-import-ruleset]");
        const formatSelect = modalElement.querySelector("[data-import-format]");
        const fileButton = modalElement.querySelector('[data-import-action="file"]');
        const acceptHint = modalElement.querySelector("[data-import-accept-hint]");
        const textBlock = modalElement.querySelector("[data-import-text-block]");
        const publishInput = modalElement.querySelector("[data-import-publish]");
        const errorBox = modalElement.querySelector("[data-import-formats-error]");
        const unavailableBox = modalElement.querySelector("[data-import-unavailable]");
        const textButton = modalElement.querySelector('[data-import-action="text"]');
        const textArea = modalElement.querySelector("[data-import-text]");
        const pdfButton = modalElement.querySelector('[data-import-action="pdf"]');
        const pdfInput = modalElement.querySelector("#characterImportPdf");
        const pdfHint = modalElement.querySelector("[data-import-pdf-hint]");
        const pdfError = modalElement.querySelector("[data-import-pdf-error]");
        const fileLabel = modalElement.querySelector("[data-import-file-label]");
        if (publishInput)
            publishInput.checked = options.publish === true;
        let entries = [];
        const currentSelection = () => ({
            ruleset: rulesetSelect?.value || "",
            format: formatSelect?.value || CORE_IMPORT_FORMAT_ID,
            publish: publishInput?.checked === true
        });
        /** 当前选中的规则集声明（可能不可用）；找不到时为 undefined。 */
        const selectedRuleset = () => entries.find((entry) => entry.ruleset_id === (rulesetSelect?.value || ""));
        /**
         * 规则集是否被插件标成「暂不支持」。
         *
         * 这条链路的意义是「不要给用户能用的错觉」：D&D 5e 目前只登记了站内 JSON，
         * 真实卡解析还没做，所以整组控件置灰 + 显示原因，而不是让用户选完文件才失败。
         */
        const selectionUnavailable = () => selectedRuleset()?.available === false;
        /** 格式联动：规则集变化时重填格式下拉，并同步文件选择框的 accept 与文本区可用性。 */
        const syncFormatOptions = () => {
            if (!formatSelect)
                return;
            const formats = selectedRuleset()?.formats || [];
            formatSelect.innerHTML = formats
                .map((format) => `<option value="${escapeHtml(format.id)}">${escapeHtml(format.label)}</option>`)
                .join("");
            syncSelectionUi();
        };
        const syncSelectionUi = () => {
            const selection = currentSelection();
            const format = resolveCharacterImportFormat(entries, selection);
            const suffixes = format?.suffixes || [];
            const accept = suffixes.filter(Boolean).join(",");
            const coreFormat = (format?.id || CORE_IMPORT_FORMAT_ID) === CORE_IMPORT_FORMAT_ID;
            const unavailable = selectionUnavailable();
            const pdf = format?.id === PDF_PREVIEW_FORMAT.id && selection.ruleset === RULESET_ID;
            if (pdfButton)
                pdfButton.hidden = unavailable || pdf || selection.ruleset !== RULESET_ID;
            if (pdfHint)
                pdfHint.hidden = !pdf;
            if (pdfError)
                pdfError.hidden = true;
            if (fileLabel)
                fileLabel.textContent = pdf ? "选择 PDF 并预览" : characterImportText("character.import.pick_file", "选择文件");
            modalElement.querySelectorAll("[data-direct-import]").forEach((el) => { el.hidden = pdf; });
            if (publishInput)
                publishInput.disabled = pdf;
            if (formatSelect)
                formatSelect.disabled = unavailable || !format;
            if (fileButton)
                fileButton.disabled = unavailable || !format;
            // 不可用时也禁用文本通道：这里不允许任何形式的「提交」，但文案照常显示。
            if (textButton)
                textButton.disabled = unavailable;
            if (textArea)
                textArea.disabled = unavailable;
            if (unavailableBox) {
                unavailableBox.hidden = !unavailable;
                unavailableBox.textContent = unavailable
                    ? (selectedRuleset()?.unavailable_reason
                        || characterImportText("character.import.unavailable", "该规则集的角色卡导入暂不支持。"))
                    : "";
            }
            if (acceptHint) {
                acceptHint.textContent = unavailable
                    ? characterImportText("character.import.unavailable_hint", "该规则集暂不支持导入，换一个规则集再试。")
                    : format
                        ? (suffixes.length
                            ? characterImportText("character.import.accept_hint", "可选文件类型：{types}", { types: suffixes.join(" / ") })
                            : characterImportText("character.import.accept_any", "该格式不限制文件后缀。"))
                        : characterImportText("character.import.no_formats", "当前没有可用的导入格式。");
            }
            // 分享文本串 / JSON 只属于站内 JSON 通道，选插件格式（如 Excel）时藏起来避免误用。
            if (textBlock)
                textBlock.hidden = !coreFormat;
            if (fileButton)
                fileButton.dataset.importAccept = accept;
        };
        const openFilePicker = () => {
            const selection = currentSelection();
            const format = resolveCharacterImportFormat(entries, selection);
            if (selectionUnavailable()) {
                notify(selectedRuleset()?.unavailable_reason
                    || characterImportText("character.import.unavailable", "该规则集的角色卡导入暂不支持。"), "warning");
                return;
            }
            if (!format) {
                notify(characterImportText("character.import.no_formats", "当前没有可用的导入格式。"), "error");
                return;
            }
            if (selection.ruleset === RULESET_ID && format.id === PDF_PREVIEW_FORMAT.id) {
                pdfInput?.click();
                return;
            }
            const input = byId("importCharacterFile");
            if (!input) {
                notify(characterImportText("character.import.no_file_input", "找不到文件选择控件。"), "error");
                return;
            }
            pendingImportSelection = selection;
            input.value = "";
            // accept 跟着所选格式的 suffixes 走，避免文件框里出现导不进来的文件。
            input.accept = format.suffixes.filter(Boolean).join(",");
            instance?.hide();
            input.click();
        };
        pdfButton?.addEventListener("click", () => {
            if (!formatSelect)
                return;
            formatSelect.value = PDF_PREVIEW_FORMAT.id;
            syncSelectionUi();
            fileButton?.focus();
        });
        let closed = false;
        const shown = new Promise((resolve) => {
            modalElement.addEventListener("shown.bs.modal", () => resolve(), { once: true });
        });
        modalElement.addEventListener("hide.bs.modal", () => { closed = true; });
        pdfInput?.addEventListener("change", async () => {
            const file = pdfInput.files?.[0];
            pdfInput.value = "";
            if (!file || !pdfError || !fileButton || !formatSelect || !rulesetSelect || fileButton.disabled)
                return;
            if (rulesetSelect.value !== RULESET_ID || formatSelect.value !== PDF_PREVIEW_FORMAT.id)
                return;
            pdfError.hidden = true;
            fileButton.disabled = formatSelect.disabled = rulesetSelect.disabled = true;
            if (fileLabel)
                fileLabel.textContent = "正在读取 PDF…";
            try {
                const draft = await previewCharacterPdf(file);
                if (closed)
                    return;
                if (!instance || !modal)
                    throw new Error("无法打开编辑器，请刷新页面后重试。");
                await shown;
                if (closed)
                    return;
                modalElement.addEventListener("hidden.bs.modal", () => {
                    if (canCreateCharacterCard())
                        openEditor(undefined, { pdfDraft: draft });
                }, { once: true });
                instance.hide();
            }
            catch (error) {
                if (closed)
                    return;
                rulesetSelect.disabled = false;
                syncSelectionUi();
                pdfError.textContent = characterErrorMessage(error);
                pdfError.hidden = false;
                fileButton.focus();
            }
        });
        fileButton?.addEventListener("click", openFilePicker);
        rulesetSelect?.addEventListener("change", syncFormatOptions);
        formatSelect?.addEventListener("change", syncSelectionUi);
        textButton?.addEventListener("click", () => {
            if (textButton.disabled)
                return;
            textButton.disabled = true;
            const publish = publishInput?.checked === true;
            void importCharacterText(textArea?.value || "", { publish })
                .then((ok) => {
                if (ok)
                    instance?.hide();
            })
                .finally(() => {
                textButton.disabled = false;
            });
        });
        if (rulesetSelect)
            rulesetSelect.disabled = true;
        if (formatSelect)
            formatSelect.disabled = true;
        if (fileButton)
            fileButton.disabled = true;
        void loadCharacterImportFormats()
            .then((loaded) => {
            entries = loaded;
            if (errorBox)
                errorBox.hidden = true;
            if (!entries.length) {
                if (errorBox) {
                    errorBox.hidden = false;
                    errorBox.textContent = characterImportText("character.import.no_formats", "当前没有可用的导入格式。");
                }
                return;
            }
            if (rulesetSelect) {
                rulesetSelect.disabled = false;
                // 不可用的规则集**仍然列出**（用户要能看到「为什么不能用」），只在标签上标注。
                const unavailableTag = characterImportText("character.import.unavailable_tag", "暂不支持");
                rulesetSelect.innerHTML = entries
                    .map((entry) => {
                    const label = entry.ruleset_label || entry.ruleset_id;
                    const text = entry.available ? label : `${label}（${unavailableTag}）`;
                    return `<option value="${escapeHtml(entry.ruleset_id)}">${escapeHtml(text)}</option>`;
                })
                    .join("");
                // 当前角色卡模块负责的规则集优先选中，减少一次手选。
                const preferred = entries.find((entry) => entry.ruleset_id === RULESET_ID) || entries[0];
                if (preferred)
                    rulesetSelect.value = preferred.ruleset_id;
            }
            syncFormatOptions();
        })
            .catch((error) => {
            if (!errorBox) {
                notify(characterImportText("character.import.formats_failed", "无法加载导入格式列表：{error}", {
                    error: characterErrorMessage(error)
                }), "error");
                return;
            }
            errorBox.hidden = false;
            errorBox.textContent = characterImportText("character.import.formats_failed", "无法加载导入格式列表：{error}", { error: characterErrorMessage(error) });
        });
        instance?.show();
    }
    /** 收集基础值超过有效上限（房间 > 用户个性化 > 管理员 > 目录默认）的技能名。 */
    function collectOverLimitSkillNames(card) {
        const occupation = getOccupation(card);
        return card.skills.reduce((names, skill) => {
            const skillKey = resolveSkillKey(skill);
            if (isUserDefinedBaseSkill(skillKey))
                return names;
            const ceiling = resolveEffectiveBase(skillKey, skill.specialtyKey || "", card.attributes, occupation);
            if (skill.base > ceiling)
                names.push(skill.name);
            return names;
        }, []);
    }
    /** 房规技能基础值上限（键为 `skillKey` 或 `skillKey.specialtyKey`）。 */
    function resolveRoomSkillBaseCeiling(skillKey, specialtyKey, overrides) {
        const overrideKey = skillBaseOverrideKey(skillKey, specialtyKey);
        if (Object.prototype.hasOwnProperty.call(overrides, overrideKey))
            return overrides[overrideKey] ?? null;
        if (specialtyKey && Object.prototype.hasOwnProperty.call(overrides, skillKey))
            return overrides[skillKey] ?? null;
        return null;
    }
    /** 角色卡基础值超过房规上限的技能名列表（绑定前提示用）。 */
    function collectCardSkillBaseOverflows(card, roomBases) {
        const overrides = roomBases || getRoomSkillBases();
        if (!Object.keys(overrides).length)
            return [];
        return card.skills.reduce((names, skill) => {
            const skillKey = resolveSkillKey(skill);
            if (isUserDefinedBaseSkill(skillKey))
                return names;
            const ceiling = resolveRoomSkillBaseCeiling(skillKey, String(skill.specialtyKey || "").trim(), overrides);
            if (ceiling !== null && skill.base > ceiling)
                names.push(skill.name);
            return names;
        }, []);
    }
    /** 进入房间绑定角色卡时，将超出房规上限的基础值裁剪为上限并重算成功率。 */
    function clampCardSkillBases(card, roomBases) {
        const overrides = roomBases || getRoomSkillBases();
        const skills = card.skills.map((skill) => {
            const skillKey = resolveSkillKey(skill);
            if (isUserDefinedBaseSkill(skillKey))
                return skill;
            const ceiling = resolveRoomSkillBaseCeiling(skillKey, String(skill.specialtyKey || "").trim(), overrides);
            if (ceiling === null || skill.base <= ceiling)
                return skill;
            return {
                ...skill,
                base: ceiling,
                value: clampNumber(skill.value - (skill.base - ceiling), 0, 99, ceiling)
            };
        });
        return createCharacterCard({ ...card, skills });
    }
    function exportActiveCard() {
        const card = visibleCharacterCards().find((item) => item.id === activeCardId);
        if (!card) {
            notify("请先选择要导出的角色卡。", "warning");
            return;
        }
        openCharacterExportDialog([card], "card");
    }
    function exportSelectedGalleryCards() {
        const selected = characterBatchStates.gallery.selected;
        if (!selected.size) {
            notify("请先在批量管理中勾选要导出的广场角色。", "warning");
            return;
        }
        const cards = galleryCards.filter((card) => selected.has(card.id));
        if (!cards.length) {
            notify("选中的广场角色已不存在，请刷新后重试。", "warning");
            return;
        }
        const denied = cards.filter((card) => !canModifyGalleryCard(card));
        if (denied.length) {
            notify("只能导出本人发布或有权管理的广场角色卡。", "error");
            return;
        }
        openCharacterExportDialog(cards, "gallery");
    }
    /** 导出方式选择弹窗：下载 JSON 文件，或复制 zlib + base64 分享文本串。 */
    function openCharacterExportDialog(cards, scope) {
        const targets = cards.filter(Boolean);
        if (!targets.length) {
            notify("没有可导出的角色卡。", "warning");
            return;
        }
        const single = targets.length === 1;
        const modalElement = document.createElement("div");
        modalElement.className = "modal fade";
        modalElement.innerHTML = `
            <div class="modal-dialog modal-dialog-centered"><div class="modal-content">
                <div class="modal-header">
                    <h5 class="modal-title">导出角色卡</h5>
                    <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
                </div>
                <div class="modal-body">
                    <p class="mb-2">即将导出${single ? `「${escapeHtml(targets[0]?.name || "")}」` : `选中的 ${targets.length} 张角色卡`}的完整角色卡数据，请选择导出方式：</p>
                    <div class="d-grid gap-2">
                        <button type="button" class="btn btn-primary" data-character-export="json">
                            <i class="fa fa-download" aria-hidden="true"></i> ${single ? "下载 JSON 文件" : `下载 ${targets.length} 个 JSON 文件`}
                        </button>
                        <button type="button" class="btn btn-outline-primary" data-character-export="text"${single ? "" : " disabled"}>
                            <i class="fa fa-copy" aria-hidden="true"></i> 复制分享文本串
                        </button>
                    </div>
                    <p class="text-muted small mt-3 mb-0">文本串是 JSON 经 zlib 压缩后再 base64 编码的裸串，可直接粘贴分享，任何标准工具都能解压还原为原始 JSON。${single ? "" : "分享文本串一次只能导出一张角色卡；批量导出请使用 JSON 文件。"}</p>
                </div>
            </div></div>`;
        document.body.appendChild(modalElement);
        const instance = typeof bootstrap !== "undefined" ? new bootstrap.Modal(modalElement) : null;
        modalElement.addEventListener("hidden.bs.modal", () => modalElement.remove());
        modalElement.querySelectorAll("[data-character-export]").forEach((button) => {
            button.addEventListener("click", () => {
                if (button.disabled)
                    return;
                const mode = button.dataset.characterExport === "text" ? "text" : "json";
                modalElement.querySelectorAll("[data-character-export]").forEach((item) => {
                    item.disabled = true;
                });
                const target = targets[0];
                const task = mode === "json" || !target
                    ? exportCharacterCardsAsJson(targets, scope)
                    : exportCharacterCardAsText(target, scope);
                void task.finally(() => {
                    instance?.hide();
                });
            });
        });
        instance?.show();
    }
    async function fetchCharacterExportBundle(card, scope) {
        const url = scope === "gallery"
            ? `/api/character-gallery/${encodeURIComponent(card.id)}/export`
            : `/api/characters/${encodeURIComponent(card.id)}/export`;
        const response = await TrpgApi.get(url);
        if (response.success && response.data?.jsonText)
            return response.data;
        throw new Error(response.message || response.error || `导出「${card.name}」失败`);
    }
    async function exportCharacterCardsAsJson(cards, scope) {
        const failures = [];
        const files = [];
        const usedNames = new Set();
        for (const card of cards) {
            try {
                const bundle = await fetchCharacterExportBundle(card, scope);
                const jsonText = bundle.jsonText || "";
                if (!jsonText)
                    throw new Error("导出内容为空");
                const baseName = bundle.filename || `${card.name || card.id}.json`;
                files.push({ name: uniqueExportName(baseName, usedNames), text: jsonText });
            }
            catch (error) {
                failures.push(`${card.name || card.id}（${characterErrorMessage(error)}）`);
            }
        }
        if (!files.length) {
            notify(`导出失败：${failures.join("、") || "没有可导出的角色卡"}`, "error");
            return;
        }
        // 多张角色卡打包成一个 zip：连续触发多个下载会被浏览器拦截，计数也会失真。
        if (files.length === 1) {
            const only = files[0];
            if (only)
                downloadCharacterExportFile(only.name, only.text);
            notify(failures.length
                ? `已导出 1 张，${failures.length} 张失败：${failures.join("、")}`
                : "角色卡 JSON 已下载。", failures.length ? "error" : "success");
            return;
        }
        const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
        downloadCharacterExportZip(files, `character-cards-${stamp}.zip`);
        notify(failures.length
            ? `已打包 ${files.length} 张，${failures.length} 张失败：${failures.join("、")}`
            : `已打包下载 ${files.length} 张角色卡（ZIP）。`, failures.length ? "error" : "success");
    }
    function uniqueExportName(name, used) {
        if (!used.has(name)) {
            used.add(name);
            return name;
        }
        const dot = name.lastIndexOf(".");
        const stem = dot > 0 ? name.slice(0, dot) : name;
        const extension = dot > 0 ? name.slice(dot) : "";
        let index = 2;
        let candidate = `${stem}-${index}${extension}`;
        while (used.has(candidate)) {
            index += 1;
            candidate = `${stem}-${index}${extension}`;
        }
        used.add(candidate);
        return candidate;
    }
    async function exportCharacterCardAsText(card, scope) {
        try {
            const bundle = await fetchCharacterExportBundle(card, scope);
            const encoded = bundle.encoded || "";
            if (!encoded) {
                notify("分享文本串生成失败。", "error");
                return;
            }
            const copied = await copyTextToClipboard(encoded);
            if (copied)
                notify("角色卡分享文本串已复制到剪贴板。", "success");
            else
                notify("复制失败，请检查浏览器剪贴板权限后重试。", "error");
        }
        catch (error) {
            notify(`导出角色卡失败：${characterErrorMessage(error)}`, "error");
        }
    }
    function downloadCharacterExportFile(filename, text) {
        downloadBlob(filename, new Blob([text], { type: "application/json;charset=utf-8" }));
    }
    function downloadCharacterExportZip(files, filename) {
        downloadBlob(filename, createStoredZip(files));
    }
    function downloadBlob(filename, blob) {
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 0);
    }
    // 仅存储（不压缩）的 ZIP 写入：多张角色卡一次下载，避免浏览器拦截连续下载。
    function createStoredZip(files) {
        const encoder = new TextEncoder();
        const parts = [];
        const central = [];
        let offset = 0;
        for (const file of files) {
            const name = encoder.encode(file.name);
            const data = encoder.encode(file.text);
            const crc = crc32(data);
            const local = new Uint8Array(30 + name.length + data.length);
            const localView = new DataView(local.buffer);
            localView.setUint32(0, 0x04034b50, true);
            localView.setUint16(4, 20, true);
            localView.setUint16(6, 0x0800, true); // 文件名使用 UTF-8
            localView.setUint16(8, 0, true); // 0 = 仅存储
            localView.setUint16(10, 0, true);
            localView.setUint16(12, 0, true);
            localView.setUint32(14, crc, true);
            localView.setUint32(18, data.length, true);
            localView.setUint32(22, data.length, true);
            localView.setUint16(26, name.length, true);
            localView.setUint16(28, 0, true);
            local.set(name, 30);
            local.set(data, 30 + name.length);
            parts.push(local);
            const directory = new Uint8Array(46 + name.length);
            const directoryView = new DataView(directory.buffer);
            directoryView.setUint32(0, 0x02014b50, true);
            directoryView.setUint16(4, 20, true);
            directoryView.setUint16(6, 20, true);
            directoryView.setUint16(8, 0x0800, true);
            directoryView.setUint16(10, 0, true);
            directoryView.setUint16(12, 0, true);
            directoryView.setUint16(14, 0, true);
            directoryView.setUint32(16, crc, true);
            directoryView.setUint32(20, data.length, true);
            directoryView.setUint32(24, data.length, true);
            directoryView.setUint16(28, name.length, true);
            directoryView.setUint16(30, 0, true);
            directoryView.setUint16(32, 0, true);
            directoryView.setUint16(34, 0, true);
            directoryView.setUint16(36, 0, true);
            directoryView.setUint32(38, 0, true);
            directoryView.setUint32(42, offset, true);
            directory.set(name, 46);
            central.push(directory);
            offset += local.length;
        }
        const centralSize = central.reduce((sum, part) => sum + part.length, 0);
        const end = new Uint8Array(22);
        const endView = new DataView(end.buffer);
        endView.setUint32(0, 0x06054b50, true);
        endView.setUint16(8, files.length, true);
        endView.setUint16(10, files.length, true);
        endView.setUint32(12, centralSize, true);
        endView.setUint32(16, offset, true);
        parts.push(...central, end);
        return new Blob(parts, { type: "application/zip" });
    }
    function crc32(bytes) {
        let crc = 0xffffffff;
        for (const byte of bytes) {
            crc ^= byte;
            for (let bit = 0; bit < 8; bit += 1) {
                crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
            }
        }
        return (crc ^ 0xffffffff) >>> 0;
    }
    async function copyTextToClipboard(text) {
        try {
            if (navigator.clipboard?.writeText) {
                await navigator.clipboard.writeText(text);
                return true;
            }
        }
        catch {
            // 权限被拒时退回 execCommand 方案。
        }
        try {
            const area = document.createElement("textarea");
            area.value = text;
            area.setAttribute("readonly", "");
            area.style.position = "fixed";
            area.style.opacity = "0";
            document.body.appendChild(area);
            area.select();
            const ok = document.execCommand("copy");
            area.remove();
            return ok;
        }
        catch {
            return false;
        }
    }
    function listCharacterCards() {
        return visibleCharacterCards().map(cloneCard);
    }
    function getCharacterCardSnapshot(cardId) {
        const card = visibleCharacterCards().find((item) => item.id === cardId);
        return card ? cloneCard(card) : null;
    }
    function notify(message, type = "info") {
        const notifier = global.showNotification;
        if (typeof notifier === "function")
            notifier(message, type);
    }
    function characterErrorMessage(error) {
        return error instanceof Error ? error.message : String(error);
    }
    function escapeHtml(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#039;");
    }
    const api = {
        ATTRIBUTE_KEYS,
        BASE_SKILLS,
        PRESET_OCCUPATIONS,
        calculateHalfAndFifth,
        calculateAttributeDisplayValues,
        calculateAttributeBaseTotal,
        calculateMaxHp,
        calculateMaxSan,
        calculateMaxMp,
        calculateMov,
        calculateOccupationSkillPoints,
        calculatePersonalInterestPoints,
        calculateBuildAndDamageBonus,
        calculateEquipmentLoad,
        groupSkillsByCategory,
        countSelectedOccupationSkills,
        validateOccupationSkillSelection,
        autoAllocateOccupationSkills,
        applySkillSpecialty,
        openSkillBaseSettings,
        reloadSkillBases,
        collectCardSkillBaseOverflows,
        clampCardSkillBases,
        rollAttributeCheck,
        generateInvestigatorName,
        generateRegionalName,
        parseAttributeRollFormula,
        rollAttributeFormula,
        randomizeAttributes,
        createCharacterCard,
        listCharacterCards,
        getCharacterCardSnapshot,
        renderCharacterDetail,
        describeCharacterCard,
        openCharacter: openUnifiedCharacter,
        createCharacter: createCharacterFromList,
        clearCharacterManagement: clearCharacterSheetState,
        reloadCharacterManagement: reloadCharacterSheet,
        initCharacterSheet
    };
    global.COC7CharacterSheet = api;
    global.clearCharacterManagement = clearCharacterSheetState;
    global.reloadCharacterManagement = reloadCharacterSheet;
    global.TrpgCharacterSheetRegistry?.register?.("coc7", {
        ...api,
        id: "coc7",
        label: "CoC 7th",
        tag: "COC",
        generateCharacter: openIdeaGenerator,
        initCharacterSheet,
        clearCharacterManagement: clearCharacterSheetState,
        reloadCharacterManagement: reloadCharacterSheet,
        supportsRuleset: (rulesetId) => normalizeRulesetId(rulesetId) === RULESET_ID,
    }, { default: true });
})(typeof window !== "undefined" ? window : globalThis);
