/**
 * Deterministic SYSU college & major suggestions aligned with
 * backend/rules/engine.py COLLEGE_ALIASES.
 */

export interface SysuCollegeEntry {
  name: string;
  aliases: string[];
  majors: string[];
  hasVerifiedProjects?: boolean;
}

export const SYSU_COLLEGES: SysuCollegeEntry[] = [
  {
    name: "岭南学院",
    aliases: ["岭院", "岭南大学学院", "中大岭南学院", "中山大学岭南学院", "中山大学岭南大学学院"],
    majors: ["金融学", "经济学", "国际经济与贸易", "财政学", "保险学", "经济学类"],
    hasVerifiedProjects: true,
  },
  {
    name: "旅游学院",
    aliases: [
      "旅游管理学院",
      "中大旅游学院",
      "中山大学旅游学院",
      "中山大学旅游管理学院",
      "旅游系",
      "旅游管理系",
      "旅院",
      "旅游与酒店管理学院",
      "酒店管理学院",
    ],
    majors: ["旅游管理", "酒店管理", "会展经济与管理", "旅游管理类"],
    hasVerifiedProjects: true,
  },
  {
    name: "管理学院",
    aliases: ["管院", "中大管理学院", "中大管院", "中山大学管理学院"],
    majors: ["工商管理", "会计学", "财务管理", "市场营销", "大数据管理与应用", "工商管理类"],
  },
  {
    name: "计算机学院",
    aliases: [
      "计院",
      "数据科学与计算机学院",
      "计算机科学与工程学院",
      "中大计算机学院",
      "中山大学计算机学院",
      "中山大学数据科学与计算机学院",
    ],
    majors: ["计算机科学与技术", "信息安全", "人工智能", "网络工程", "计算机类"],
  },
  {
    name: "外国语学院",
    aliases: ["外院", "中大外国语学院", "中山大学外国语学院"],
    majors: ["英语", "法语", "德语", "日语", "外国语言文学类"],
  },
  {
    name: "国际翻译学院",
    aliases: ["翻院", "翻译学院", "中山大学国际翻译学院"],
    majors: ["翻译", "英语", "西班牙语", "俄语", "阿拉伯语", "朝鲜语"],
  },
  {
    name: "商学院",
    aliases: ["中大商学院", "中山大学商学院"],
    majors: ["经济学", "工商管理", "金融学"],
  },
  {
    name: "国际金融学院",
    aliases: ["国金", "国金院", "中山大学国际金融学院"],
    majors: ["金融学", "会计学", "经济学"],
  },
  {
    name: "法学院",
    aliases: ["中大法学院", "中山大学法学院"],
    majors: ["法学"],
  },
  {
    name: "数学学院",
    aliases: ["数院", "数学与计算科学学院", "中山大学数学学院"],
    majors: ["数学与应用数学", "统计学", "信息与计算科学", "数学类"],
  },
  {
    name: "政治与公共事务管理学院",
    aliases: ["政务学院", "政管学院", "政管", "中山大学政治与公共事务管理学院"],
    majors: ["行政管理", "政治学与行政学"],
  },
  {
    name: "信息管理学院",
    aliases: ["信管", "信管院", "中山大学信息管理学院"],
    majors: ["信息管理与信息系统", "图书馆学", "档案学"],
  },
  {
    name: "社会学与人类学学院",
    aliases: ["社人院", "社会学与人类学系", "中山大学社会学与人类学学院"],
    majors: ["社会学", "人类学", "社会工作"],
  },
  {
    name: "中国语言文学系",
    aliases: ["中文系", "中国语言文学学院", "中山大学中文系", "中山大学中国语言文学系"],
    majors: ["汉语言文学"],
  },
  {
    name: "人工智能学院",
    aliases: ["智院", "中山大学人工智能学院"],
    majors: ["人工智能"],
  },
  {
    name: "软件工程学院",
    aliases: ["软院", "中山大学软件工程学院"],
    majors: ["软件工程"],
  },
];

function normalizeKey(raw: string): string {
  return (raw || "")
    .trim()
    .toLowerCase()
    .replace(/[\s\u3000\-_()（）【】[\]·.]/g, "");
}

const COLLEGE_LOOKUP = new Map<string, SysuCollegeEntry>();
for (const entry of SYSU_COLLEGES) {
  COLLEGE_LOOKUP.set(normalizeKey(entry.name), entry);
  for (const alias of entry.aliases) {
    COLLEGE_LOOKUP.set(normalizeKey(alias), entry);
  }
}

/**
 * Resolve a student-entered college name (or SYSU alias) to its canonical entry.
 */
export function resolveSysuCollege(raw: string): SysuCollegeEntry | null {
  const key = normalizeKey(raw);
  if (!key) return null;
  const direct = COLLEGE_LOOKUP.get(key);
  if (direct) return direct;
  const stripped = key.replace(/^(?:中山大学|中大)/, "");
  if (stripped && COLLEGE_LOOKUP.has(stripped)) {
    return COLLEGE_LOOKUP.get(stripped) ?? null;
  }
  return null;
}

export const QUICK_COLLEGE_NAMES = [
  "岭南学院",
  "旅游学院",
  "管理学院",
  "计算机学院",
  "外国语学院",
] as const;
