#!/usr/bin/env node
/*
 * Générateur Word du rapport hebdomadaire « المرصد » — programme figé.
 *
 * Usage : node generer_rapport.js calculs.json textes.json entete.png sortie.docx
 *   calculs.json : produit par calcul_rapport.py (tous les chiffres et phrases chiffrées)
 *   textes.json  : textes rédigés par l'agent, SANS chiffre : {"resume": "...", "notes": {"1": "...", ...}}
 *   entete.png   : en-tête officiel du Conseiller (reproduit tel quel, en fond de la page de garde)
 *
 * Charte : Louguiya pour toute lettre arabe, LouguiyaFR pour toute lettre latine (et la virgule,
 * absente de Louguiya) ; chiffres 0-9 uniquement ; couleurs de l'identité visuelle du rapport 1.
 */
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType, ShadingType,
  AlignmentType, BorderStyle, Header, Footer, PageNumber, ImageRun, PageBreak, VerticalAlign,
  HorizontalPositionRelativeFrom, VerticalPositionRelativeFrom, TextWrappingType, FrameAnchorType,
} = require("docx");

const VERSION = "1.19.0";  // 1.19.0 : sous-ligne « منها اجتماعات للجان وزارية » sous la ligne du Premier Ministère du tableau comparatif (réunions présidées par le Premier ministre avec au moins un ministre ; couvertures de presse seulement, « لا ينطبق » ailleurs) et sa note sous le tableau (décision du 2027/01/02) ; 1.18.0 : année écrite une seule fois dans toute période dont les deux dates sont de la même année, partout dans le document : en-tête des pages et phrase du résumé comprises (décision du 2027/01/01) ; 1.17.0 : alignement sur le rapport 0005 envoyé (décisions du 2027/01/01) : identification « الفترة المرجعية للرصد » et « وجهة التقرير » ; premier jour du mois « فاتح » ; année écrite une seule fois quand les deux dates d'une période sont de la même année (couverture et tableau d'identification) ; dates en chiffres au format aaaa/mm/jj, écrites dans une portion de gauche à droite pour que Word ne les inverse pas (couverture, en-tête des fiches « منذ 2026/12/04 », certificats des sites) ; « لا ينطبق » dans les cases vides de la sous-ligne des autorités locales ; annexe « (كالاجتماع…) » et « (كالتفاعلات…) » ; 1.16.0 : textes fixes alignés sur le rapport 0004 validé (titre de couverture en deux lignes, identification, notes du tableau comparatif, tableau des activités communes, notes des sites, annexe) ; seuil d'accès (98 %) expliqué dans la partie رابعا, « انقطاع عابر » sous ce seuil ; introduction de la partie رابعا reformulée ; note des autorités locales élargie (conseils régionaux, structures locales) ; 1.15.0 : ligne du Conseil des ministres du tableau comparatif, « لا ينطبق » au lieu de « غ.م » ; 1.14.0 : fiches, colonne « التغير التراكمي منذ 12/04 » (base unique, semaine du 04/12), variations des abonnés, des jours sans publication et des interactions définitives, « لا ينطبق » pour les interactions provisoires, ligne « التجاوب » retirée ; 1.13.0 : sous-ligne « منها أنشطة للسلطات المحلية » sous la ligne de l'Intérieur du tableau comparatif ; 1.12.0 : site aux mesures écartées affiché « غ.م » partout (1.11.0 : « غ.م » pour les publications d'un site jamais joignable)
const [, , fCalc, fTextes, fEntete, fSortie, option] = process.argv;
const ESSAI = option === "--essai";   // répétition : mention « نسخة تجريبية » sur chaque page
const C = JSON.parse(fs.readFileSync(fCalc, "utf8"));
const T = fs.existsSync(fTextes) ? JSON.parse(fs.readFileSync(fTextes, "utf8")) : { resume: "", notes: {} };
// Les textes de l'agent ne contiennent AUCUN chiffre (les phrases chiffrées sont écrites par les programmes)
{
  const tous = [T.resume || "", ...Object.values(T.notes || {})].join(" ");
  if (/[0-9\u0660-\u0669\u06F0-\u06F9]/.test(tous)) { console.error("REFUS : chiffre présent dans textes.json"); process.exit(2); }
  if (/[\u202A-\u202E\u2066-\u2069\u200E\u200F\u061C]/.test(tous)) { console.error("REFUS : caractère de contrôle de direction dans textes.json"); process.exit(2); }
}
const NOMS = JSON.parse(fs.readFileSync(path.join(__dirname, "structures.json"), "utf8")).structures;

// ----------------------------------------------------------------- couleurs (charte)
const K = {
  marine: "18365D", titre: "14324F", orFilet: "C69A2E", orOrn: "C9A227", vertCouv: "0B7A3E",
  vert: "1E7A52", violet: "7A4E8C", orange: "B5651D", rouge: "C1272D", canard: "0F6E73",
  encre: "23303F", gris: "5B6573", puce: "60CAF3", fond1: "EEF2F6", fond2: "F3F6F9", filet: "C2CCD6", blanc: "FFFFFF",
};
const AR = "Louguiya", FR = "LouguiyaFR";

// ----------------------------------------------------------------- dates
const MOIS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغشت", "سبتمبر", "أكتوبر", "نوفمبر", "دجمبر"];
const dt = (s) => new Date(s + "T00:00:00Z");
const p2 = (n) => String(n).padStart(2, "0");
// Premier jour du mois : « فاتح يناير » (rapport 0005 envoyé) ; sinon « 07 يناير »
const jourMois = (d) => `${d.getUTCDate() === 1 ? "فاتح" : p2(d.getUTCDate())} ${MOIS[d.getUTCMonth()]}`;
const dateLongue = (s) => { const d = dt(s); return `${jourMois(d)} ${d.getUTCFullYear()}`; };
// Période dont les deux dates sont de la même année : l'année n'est écrite qu'une fois (« فاتح يناير إلى 07 يناير 2027 »)
const periodeCourte = (a, b) => (dt(a).getUTCFullYear() === dt(b).getUTCFullYear()
  ? `${jourMois(dt(a))} إلى ${dateLongue(b)}` : `${dateLongue(a)} إلى ${dateLongue(b)}`);
// Date en chiffres, format arabe aaaa/mm/jj (décision du 2027/01/01)
const dateChiffres = (s) => s.slice(0, 10).replace(/-/g, "/");
// Base des variations cumulées des fiches : semaine du 2026/12/04 (décision du 25/12/2026)
const DATE_BASE = "2026-12-04";
const debut = C.semaine.debut, fin = C.semaine.fin;
const envoi = (() => { const d = dt(fin); d.setUTCDate(d.getUTCDate() + 1); return d; })();
const dateEnvoi = dateChiffres(envoi.toISOString());
const numeroCourt = parseInt(C.numero, 10);
const PERIODE = periodeCourte(debut, fin);   // année écrite une fois si les deux dates sont de la même année (partout, décision du 2027/01/01)

// ----------------------------------------------------------------- texte arabe / latin
// Découpe une chaîne en passages arabes (rtl, Louguiya) et latins (ltr, LouguiyaFR).
// La virgule latine « , » et la puce « • » sont toujours en LouguiyaFR (absentes de Louguiya).
const RE_AR = /[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿«»]/;
const RE_LAT = /[A-Za-zÀ-ÿ,•@]/;
// Règle arabe des signes : « + » ou « - » se place devant le nombre (à sa droite), « % » après le nombre
// (à sa gauche). La notation des programmes, « %0,47+ », donne l'ordre visuel de gauche à droite. Pour que
// Word comme tout autre lecteur l'affiche ainsi, quel que soit le contexte (phrase arabe ou cellule), le
// nombre est écrit dans une portion de gauche à droite, encadrée de deux marques de droite à gauche
// (U+200F, invisibles), le signe étant placé avant le nombre dans une portion de droite à gauche.
const RE_NOMBRE_SIGNE = /\d{4}\/\d{2}\/\d{2}|%\d[\d.,]*[+\-]?|(?<![\d.,])\d[\d.,]*[+\-](?!\d)/g;
// Une date aaaa/mm/jj (1.17.0) suit le même chemin, sans signe : écrite de gauche à droite entre deux marques,
// sinon Word l'inverse dans un paragraphe arabe (« 01/01/2027 »).
const RLM = "\u200F";
function runs(texte, o = {}) {
  const out = [];
  const s = String(texte);
  let i = 0;
  for (const m of s.matchAll(RE_NOMBRE_SIGNE)) {
    out.push(...runsSimples(s.slice(i, m.index), o));
    const signe = /^\d{4}\//.test(m[0]) ? "" : /[+\-]$/.test(m[0]) ? m[0].slice(-1) : "";
    const corps = signe ? m[0].slice(0, -1) : m[0];
    const portion = (txt, rtl) => new TextRun({ text: txt, bold: o.bold, size: o.size || 22, color: o.color || K.encre, rightToLeft: rtl,
      font: { ascii: FR, hAnsi: FR, cs: FR, eastAsia: FR }, sizeComplexScript: o.size || 22, boldComplexScript: o.bold });
    out.push(portion(RLM + signe, true), portion(corps, false), portion(RLM, true));
    i = m.index + m[0].length;
  }
  out.push(...runsSimples(s.slice(i), o));
  return out;
}
function runsSimples(texte, o = {}) {
  const out = [];
  let buf = "", mode = null;
  const pousser = () => {
    if (!buf) return;
    const ar = mode !== "fr";
    out.push(new TextRun({
      text: buf, bold: o.bold, size: o.size || 22, color: o.color || K.encre, rightToLeft: ar,
      font: { ascii: FR, hAnsi: FR, cs: ar ? AR : FR, eastAsia: FR }, sizeComplexScript: o.size || 22, boldComplexScript: o.bold,
    }));
    buf = "";
  };
  for (const ch of String(texte)) {
    const m = RE_AR.test(ch) ? "ar" : RE_LAT.test(ch) ? "fr" : null;   // null : neutre (espace, chiffre, ponctuation commune)
    if (m && mode && m !== mode) pousser();
    if (m) mode = m;
    if (!mode) mode = "ar";
    buf += ch;
  }
  pousser();
  return out;
}
const para = (texte, o = {}) => new Paragraph({
  bidirectional: o.ltr ? false : true, alignment: o.align || (o.ltr ? AlignmentType.LEFT : AlignmentType.RIGHT),
  spacing: { before: o.before ?? 0, after: o.after ?? 80, line: o.line || 300 }, keepNext: o.keepNext,
  children: Array.isArray(texte) ? texte : runs(texte, o), border: o.border, shading: o.shading, indent: o.indent,
});

// ----------------------------------------------------------------- tableaux
const bord = { style: BorderStyle.SINGLE, size: 4, color: K.filet };
const bords = { top: bord, bottom: bord, left: bord, right: bord };
function cellule(texte, larg, o = {}) {
  return new TableCell({
    width: { size: larg, type: WidthType.DXA }, borders: bords, verticalAlign: VerticalAlign.CENTER,
    shading: o.fond ? { type: ShadingType.CLEAR, color: "auto", fill: o.fond } : undefined,
    margins: { top: 50, bottom: 50, left: 80, right: 80 }, rowSpan: o.rowSpan, columnSpan: o.colSpan,
    children: [para(texte, { size: o.size || 18, bold: o.bold, color: o.color, align: o.align || AlignmentType.CENTER, after: 0, line: 260 })],
  });
}
function tableau(largeurs, lignes) {
  // Tableau de droite à gauche : la première colonne fournie est la plus à droite.
  return new Table({
    visuallyRightToLeft: true, width: { size: largeurs.reduce((a, b) => a + b, 0), type: WidthType.DXA },
    columnWidths: largeurs, rows: lignes.map((l) => new TableRow({ cantSplit: true, tableHeader: l.entete, children: l.cellules })),
  });
}
const bandeau = (texte) => new Paragraph({
  bidirectional: true, alignment: AlignmentType.RIGHT, spacing: { before: 120, after: 200 }, keepNext: true,
  shading: { type: ShadingType.CLEAR, color: "auto", fill: K.marine },
  border: { right: { style: BorderStyle.SINGLE, size: 36, color: K.orFilet, space: 8 } },
  children: runs(texte, { size: 34, bold: true, color: K.blanc }),
});
const sautPage = () => new Paragraph({ children: [new PageBreak()] });

// ----------------------------------------------------------------- accord des nombres (mêmes règles que accords.py)
const NOMSF = { "ساعة": ["ساعة", "ساعتان", "ساعات", "ساعة"], "تغطية": ["تغطية", "تغطيتان", "تغطيات", "تغطية"],
  "منشور": ["منشور", "منشوران", "منشورات", "منشورا"], "تقرير": ["تقرير", "تقريران", "تقارير", "تقريرا"] };
function nombreNom(n, nom) {
  const [sing, duel, plur, accs] = NOMSF[nom]; const d2 = Math.abs(n) % 100;
  const mot = (n >= 100 && d2 <= 2) || d2 === 1 || n === 0 ? sing : d2 === 2 ? duel : d2 <= 10 ? plur : accs;
  return n === 2 ? duel : `${String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ".")} ${mot}`;
}

// ----------------------------------------------------------------- valeurs
const NAQ = "ناقصة", GM = "غ.م", NA = "لا ينطبق";
const mil = (n) => String(Math.abs(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
// valeurs Facebook : une valeur absente (null) s'affiche « ناقصة », jamais 0
const vMil = (x) => (x == null ? NAQ : mil(x));
const vTxt = (x) => (x == null ? NAQ : String(x));
const pct = (x) => `%${x.toFixed(x % 1 === 0 ? 0 : 1).replace(".", ",")}`;
const fb = (n) => (C.facebook.structures || {})[n];
const presse = (n) => C.presse.structures[n];
const acc = (n) => C.sites.accessibilite[n];
const pub = (n) => C.sites.publications.structures[n];
const sansSite = (n) => !acc(n);
// Site lu au moins une fois pendant la semaine : sinon ses publications sont inconnues et s'affichent « غ.م », jamais 0
const siteLu = (n) => { const a = acc(n); return !!(a && a.tests && a.accessibilite > 0); };
// Évolution hebdomadaire des abonnés dans la fiche, comme dans le rapport 1 : nombre et pourcentage, « 426+ (%0,47+) »
const varSemaine = (f) => (f.variation_abs != null && /^%/.test(f.variation || "")
  ? `${mil(f.variation_abs)}${f.variation_abs > 0 ? "+" : f.variation_abs < 0 ? "-" : ""} (${f.variation})` : f.variation);

// ----------------------------------------------------------------- page de garde
function pageGarde() {
  // En-tête officiel reproduit tel quel : bandeau du haut et pied, à l'échelle exacte de la page A4
  const haut = fs.readFileSync(fEntete.replace(/\.png$/, "_haut.png")), bas = fs.readFileSync(fEntete.replace(/\.png$/, "_bas.png"));
  const flottant = (y) => ({ horizontalPosition: { relative: HorizontalPositionRelativeFrom.PAGE, offset: 0 },
    verticalPosition: { relative: VerticalPositionRelativeFrom.PAGE, offset: y }, wrap: { type: TextWrappingType.NONE }, behindDocument: true });
  const cadre = (x, y, w, texte) => new Paragraph({ frame: { type: "absolute", position: { x, y }, width: w, height: 280,
    anchor: { horizontal: FrameAnchorType.PAGE, vertical: FrameAnchorType.PAGE } }, bidirectional: true,
    alignment: AlignmentType.CENTER, spacing: { after: 0 }, children: runs(texte, { size: 18, color: K.encre }) });
  return [
    new Paragraph({ spacing: { after: 0 }, children: [
      new ImageRun({ type: "png", data: haut, transformation: { width: 794, height: 203 }, floating: flottant(0) }),
      new ImageRun({ type: "png", data: bas, transformation: { width: 794, height: 56 }, floating: flottant(10160000) }),
    ] }),
    // Seuls champs saisis : la date et le numéro, sur les lignes prévues de l'en-tête
    cadre(7650, 1990, 1800, dateEnvoi),
    cadre(7300, 2360, 2700, C.numero),
    ...(ESSAI ? [para("نسخة تجريبية، ليست للإرسال", { size: 28, bold: true, color: K.rouge, align: AlignmentType.CENTER, before: 1400, after: 0 })] : []),
    para("", { after: ESSAI ? 900 : 2600 }),
    para("التقرير الأسبوعي لرصد الحضور الرقمي المؤسسي", { size: 52, bold: true, color: K.titre, align: AlignmentType.CENTER, after: 120, line: 520 }),
    para("للقطاعات الممثلة في خلية الاستشاريات الاتصالية", { size: 52, bold: true, color: K.titre, align: AlignmentType.CENTER, after: 120, line: 520 }),
    new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 300 },
      border: { bottom: { style: BorderStyle.SINGLE, size: 8, color: K.orOrn, space: 4 } }, indent: { left: 3500, right: 3500 }, children: [] }),
    new Paragraph({ bidirectional: true, alignment: AlignmentType.CENTER, spacing: { before: 100, after: 200 }, indent: { left: 2600, right: 2600 },
      shading: { type: ShadingType.CLEAR, color: "auto", fill: K.vertCouv }, children: runs(`العدد ${numeroCourt}`, { size: 30, bold: true, color: K.blanc }) }),
    para(`الفترة من ${PERIODE}`, { size: 26, bold: true, color: K.titre, align: AlignmentType.CENTER, after: 1900 }),
    new Paragraph({ indent: { left: 2000, right: 2000 }, border: { top: { style: BorderStyle.SINGLE, size: 4, color: K.filet, space: 6 } }, children: [] }),
    para("إعداد:", { size: 18, color: K.gris, align: AlignmentType.CENTER, after: 60 }),
    para("محمد المشري الرباني", { size: 26, bold: true, color: K.titre, align: AlignmentType.CENTER, after: 60 }),
    para("المستشار الفني المكلف بالاتصال", { size: 20, color: K.gris, align: AlignmentType.CENTER, after: 0 }),
  ];
}

// ----------------------------------------------------------------- I. résumé
function resume() {
  const L = [8800, 2000];
  const ident = (k, v) => ({ cellules: [cellule(k, L[1], { fond: K.fond1, bold: true, align: AlignmentType.RIGHT }), cellule(v, L[0], { align: AlignmentType.RIGHT })] });
  const suivant = new Date(envoi); const sf = new Date(envoi); sf.setUTCDate(sf.getUTCDate() + 6);
  const iso = (d) => d.toISOString().slice(0, 10);
  const out = [
    tableau([L[1], L[0]], [
      ident("الفترة المرجعية للرصد", `من ${PERIODE}`),
      ident("تاريخ الإرسال", `يوم الجمعة ${dateLongue(iso(envoi))}`),
      ident("وجهة التقرير", "معالي وزير التحول الرقمي وعصرنة الإدارة وفريق الاتصال بالوزارة، مع نسخة إلى منسق خلية الاستشاريات الاتصالية"),
      ident("الخطوة الموالية", `التقرير ${numeroCourt + 1} (يغطي الأسبوع: ${periodeCourte(iso(suivant), iso(sf))})`),
    ]),
    para("", { after: 120 }),
    bandeau("أولا: الملخص التنفيذي"),
    para("يرصد هذا العمل الأسبوعي الحضورَ الرقمي المؤسسي للقطاعات الممثلة في خلية الاستشاريات الاتصالية التي يرأسها المستشار المكلف بالاتصال بديوان صاحب المعالي الوزير الأول، ويعرض نتائج القطاعات وفق ترتيبها البروتوكولي، دون تصنيفها حسب الأداء.", { align: AlignmentType.JUSTIFIED }),
    para(`يغطي التقرير الحالي الفترة الممتدة من ${PERIODE}، عبر ثلاث قنوات هي: الصفحات الرسمية للقطاعات على فيسبوك، ومواقعها الإلكترونية، والتغطيات المتعلقة بأنشطتها على المواقع الإخبارية الموريتانية الخاصة.`, { align: AlignmentType.JUSTIFIED }),
  ];
  out.push(para("أبرز النتائج", { size: 26, bold: true, color: K.marine, before: 120 }));
  const P = C.phrases;
  const fbManque = C.facebook.etat === NAQ;
  const items = [];
  if (fbManque) items.push("الجمهور والنشاط والتفاعل: لم تُرصد معطيات فيسبوك لهذا الأسبوع (ناقصة).");
  // Ordre du rapport 1 : الجمهور، النشاط والتفاعل، المحتوى (texte de l'agent, sans chiffre)، التوثيق والتسمية، المواقع، التغطية
  const contenu = T.resume ? `المحتوى: ${T.resume}` : "";
  [P.facebook_audience, P.facebook_production, P.facebook_interaction, P.facebook_reserve, contenu, P.facebook_identite,
    P.publications_sites, P.sites, P.presse, P.activites_communes].forEach((s) => s && items.push(s));
  items.forEach((s) => out.push(new Paragraph({ bidirectional: true, alignment: AlignmentType.JUSTIFIED, spacing: { after: 80, line: 300 },
    numbering: { reference: "puces", level: 0 }, children: runs(s) })));
  return out;
}

// ----------------------------------------------------------------- II. tableau comparatif
function comparatif() {
  const L = [450, 2250, 1050, 950, 850, 850, 950, 950, 950, 900, 950];
  const ent = ["م", "القطاع", "المتابعون على فيسبوك", "التغير الأسبوعي للمتابعين", "منشورات فيسبوك", "منشورات الموقع",
    "إجمالي التفاعلات (مؤقت)", "وسيط نسبة التفاعل (مؤقت)", "وسيط نسبة التفاعل للأسبوع السابق (نهائي)",
    "التغطيات: أنشطة القطاع المنفردة", "التغطيات: أنشطة مشتركة"];
  const lignes = [{ entete: true, cellules: ent.map((e, i) => cellule(e, L[i], { fond: K.marine, color: K.blanc, bold: true, size: 15 })) }];
  // Conseil des ministres (département 0) : une ligne par séance, avec sa date, avant la ligne 1, sans numéro ni fiche ;
  // ses couvertures entrent dans le total du résumé
  const cm = C.presse && C.presse.conseil;
  const lig0 = (titre, val) => lignes.push({ cellules: ["", titre, NA, NA, NA, NA, NA, NA, NA, val, NA].map((x, i) =>
    cellule(x, L[i], { size: 16, fond: K.fond2, align: i === 1 ? AlignmentType.RIGHT : AlignmentType.CENTER })) });
  const NOM_CM = "الاجتماع الأسبوعي لمجلس الوزراء";
  if (!cm) lig0(NOM_CM, NAQ);
  else if (!(cm.seances || []).length && !cm.sans_seance) lig0(NOM_CM, String(cm.couvertures || 0));
  else {
    (cm.seances || []).forEach((s) => lig0(`${NOM_CM} (${dateLongue(s.date)})`, String(s.couvertures)));
    if (cm.sans_seance) lig0(`${NOM_CM} (تاريخ غير محدد)`, String(cm.sans_seance));
  }
  for (let n = 1; n <= 32; n++) {
    const f = fb(n);
    const v = [String(n), NOMS[n],
      f ? vMil(f.abonnes) : NAQ, f ? f.variation : NAQ, f ? vTxt(f.publications) : NAQ,
      siteLu(n) ? String(pub(n).publications) : GM,
      f ? vMil(f.interactions) : NAQ, f ? f.taux_median : NAQ, f ? f.taux_median_precedent : NAQ,
      String(presse(n).couvertures), String(presse(n).communes || 0)];
    lignes.push({ cellules: v.map((x, i) => cellule(x, L[i], { size: 16, align: i === 1 ? AlignmentType.RIGHT : AlignmentType.CENTER })) });
    // Sous-ligne du Premier Ministère (décision du 2027/01/02) : réunions présidées par le Premier ministre avec au moins un ministre, comprises dans ses couvertures
    if (n === 1) {
      const cm = C.presse && C.presse.etat !== NAQ ? String(presse(1).comites_ministeriels || 0) : NAQ;
      const s = ["", "منها اجتماعات للجان وزارية", NA, NA, NA, NA, NA, NA, NA, cm, NA];
      lignes.push({ cellules: s.map((x, i) => cellule(x, L[i], { size: 15, color: K.gris, align: i === 1 ? AlignmentType.RIGHT : AlignmentType.CENTER })) });
    }
    // Sous-ligne de l'Intérieur (décision du 23/12/2026) : activités des autorités locales, comprises dans ses couvertures
    if (n === 6) {
      const al = C.presse && C.presse.etat !== NAQ ? String(presse(6).autorites_locales || 0) : NAQ;
      const s = ["", "منها أنشطة للسلطات المحلية (الإدارة الإقليمية والمنتخبون المحليون)", NA, NA, NA, NA, NA, NA, NA, al, NA];   // 1.17.0 : « لا ينطبق » (rapport 0005 envoyé)
      lignes.push({ cellules: s.map((x, i) => cellule(x, L[i], { size: 15, color: K.gris, align: i === 1 ? AlignmentType.RIGHT : AlignmentType.CENTER })) });
    }
  }
  // Notes sous le tableau : celles du rapport 1, puis la note des activités communes
  const note = (s, o = {}) => para(s, { size: 16, color: K.gris, align: AlignmentType.JUSTIFIED, before: o.before ?? 0, after: o.after ?? 40 });
  return [bandeau("ثانيا: الجدول المقارن للقطاعات"), tableau(L, lignes),
    note("المصدر: الصفحات الرسمية للقطاعات على فيسبوك، ومواقعها الإلكترونية، والمواقع الإخبارية الموريتانية الخاصة.", { before: 80 }),
    note("القيم «المؤقتة» مقيسة لحظة إغلاق الأسبوع (الجمعة 00:00). القيم «النهائية» مقيسة بعد ستة أيام من النشر، وهي المعتمدة في المقارنة بين الأسابيع."),
    note("تخص التغطيات ما نشرته المواقع الإخبارية الموريتانية الخاصة. ويحتسب النشاط المشترك مرة واحدة في جدول الأنشطة المشتركة، ولا يدرج ضمن التغطيات القطاعية."),
    note("يضم سطر «الاجتماع الأسبوعي لمجلس الوزراء» تغطيات بيانات المجلس وقراراته، وهي محتسبة في إجمالي التغطيات دون أن تُنسب إلى قطاع معين."),
    note("يضم سطر «منها اجتماعات للجان وزارية» تغطيات الاجتماعات التي يترأسها الوزير الأول بمشاركة وزير أو أكثر، بحضور مسؤولين آخرين من القطاع العام أو الخاص أو من النقابات أو دونهم، وهي محتسبة ضمن التغطيات المنفردة للوزارة الأولى. ولا يشمل الاجتماعات التي يترأسها رئيس الجمهورية، ولا اجتماعات الوزراء التي لا يترأسها الوزير الأول."),
    note("يضم سطر «منها أنشطة للسلطات المحلية» تغطيات أنشطة السلطات المحلية، أي الولايات والمقاطعات والمراكز الإدارية والبلديات والمجالس الجهوية، ومن يتولاها من ولاة وحكام ورؤساء مراكز إدارية وعمد ورؤساء مجالس جهوية وأعضائها، وهي محتسبة ضمن التغطيات المنفردة لوزارة الداخلية وترقية اللامركزية والتنمية المحلية."),
    note("في غياب أهداف اتصالية محددة، فإن هذا الجدول يقارن دون أن يرتب.", { after: 160 }),
    ...activitesCommunes()];
}

// ----------------------------------------------------------------- II bis. registre des activités communes (scénario D)
function activitesCommunes() {
  const A = (C.presse && C.presse.activites) || [];
  const titre = para("الأنشطة المشتركة بين القطاعات", { size: 26, bold: true, color: K.marine, before: 160, after: 120, keepNext: true });
  if (!A.length) return [titre, para("لم يُرصد خلال الأسبوع أي نشاط مشترك بين القطاعات.", { align: AlignmentType.JUSTIFIED })];
  const L = [500, 1500, 2200, 4800, 1100];
  const lignes = [{ entete: true, cellules: ["م", "التاريخ", "طبيعة النشاط", "القطاعات المعنية", "التغطيات"].map((e, i) => cellule(e, L[i], { fond: K.marine, color: K.blanc, bold: true, size: 16 })) }];
  A.forEach((a, i) => lignes.push({ cellules: [String(i + 1), dateLongue(a.date), a.nature, a.depts.map((d) => NOMS[d] + ((a.precisions || {})[d] ? ` (${a.precisions[d]})` : "")).join(" و"), String(a.couvertures)]
    .map((x, j) => cellule(x, L[j], { size: 16, align: j === 3 ? AlignmentType.RIGHT : AlignmentType.CENTER })) }));
  return [titre, tableau(L, lignes)];
}

// ----------------------------------------------------------------- III. cartes
function carte(n) {
  const L = [1500, 4200, 1500, 1700, 1900];
  const f = fb(n), a = acc(n), pu = pub(n), pr = presse(n);
  const axe = (t, coul, k) => cellule(t, L[0], { fond: coul, color: K.blanc, bold: true, rowSpan: k, size: 17 });
  const vide = () => cellule("", L[0], { fond: K.fond2 });
  const ligne = (premiere, ind, val, sem = GM, cum = GM) => ({ cellules: [premiere, cellule(ind, L[1], { align: AlignmentType.RIGHT }), cellule(val, L[2]), cellule(sem, L[3]), cellule(cum, L[4])] }).cellules.filter(Boolean);
  const ent = { entete: true, cellules: ["المحور", "المؤشر", "القيمة", "التغير الأسبوعي", `التغير التراكمي منذ ${dateChiffres(DATE_BASE)}`].map((e, i) => cellule(e, L[i], { fond: K.marine, color: K.blanc, bold: true, size: 17 })) };
  // Variations calculées par calcul_rapport (C.variations) ; « غ.م » quand la valeur manque d'un côté
  const V = ((C.variations || {}).structures || {})[n] || {};
  const sem = (k) => (V[k] && V[k].sem) || GM, cum = (k) => (V[k] && V[k].cum) || GM;
  const accTxt = !a || a.ecartee ? GM : a.tests ? `${pct(a.accessibilite)} / ${a.accessibilite_pointe == null ? GM : pct(a.accessibilite_pointe)}` : NAQ;
  const rows = [
    ent,
    { cellules: ligne(axe("الجمهور", K.vert), "عدد المتابعين", f ? vMil(f.abonnes) : NAQ, f ? varSemaine(f) : GM, cum("abonnes")) },
    { cellules: ligne(axe("الإنتاج", K.marine), "عدد منشورات الأسبوع على فيسبوك", f ? vTxt(f.publications) : NAQ, sem("publications_fb"), cum("publications_fb")) },
    { cellules: ligne(vide(), "عدد المنشورات الجديدة على الموقع", siteLu(n) ? String(pu.publications) : GM, sem("publications_site"), cum("publications_site")) },
    { cellules: ligne(vide(), "منها منشورات باللغتين", siteLu(n) ? String(pu.dont_bilingues) : GM, sem("bilingues_site"), cum("bilingues_site")) },
    { cellules: ligne(vide(), "عدد الأيام دون نشر (كل القنوات)", f ? vTxt(f.jours_sans_publication) : NAQ, sem("jours_sans_publication"), cum("jours_sans_publication")) },
    { cellules: ligne(axe("التفاعل (الأسبوع الحالي، مؤقت)", K.violet), "إجمالي ردود الفعل", f ? vMil(f.reactions) : NAQ, NA, NA) },
    { cellules: ligne(vide(), "إجمالي التعليقات", f ? vMil(f.commentaires) : NAQ, NA, NA) },
    { cellules: ligne(vide(), "إجمالي المشاركات", f ? vMil(f.partages) : NAQ, NA, NA) },
    { cellules: ligne(vide(), "إجمالي التفاعلات", f ? vMil(f.interactions) : NAQ, NA, NA) },
    { cellules: ligne(vide(), "وسيط نسبة التفاعل", f ? f.taux_median : NAQ, NA, NA) },
    { cellules: ligne(axe("التفاعل (الأسبوع السابق، نهائي)", K.violet), "إجمالي التفاعلات", f ? vMil(f.interactions_precedent) : NAQ, sem("interactions_finales"), cum("interactions_finales")) },
    { cellules: ligne(vide(), "وسيط نسبة التفاعل", f ? f.taux_median_precedent : NAQ, sem("taux_final"), cum("taux_final")) },
    { cellules: ligne(axe("المواقع الإخبارية الموريتانية الخاصة", K.rouge), "تغطيات أنشطة القطاع المنفردة", String(pr.couvertures), sem("couvertures"), cum("couvertures")) },
    { cellules: ligne(vide(), "تغطيات الأنشطة المشتركة (تُعرض منفصلة ولا تُجمع)", String(pr.communes || 0), sem("communes"), cum("communes")) },
    { cellules: ligne(axe("الموقع الإلكتروني للقطاع", K.canard), "نسبة إتاحة الموقع (كل الساعات / أوقات الذروة)", accTxt, sem("acces"), cum("acces")) },
  ];
  // Légende : paragraphe chiffré écrit par calcul_rapport (C.legendes) + note qualitative de l'agent (sans chiffre)
  const morceaux = [];
  if (C.legendes && C.legendes[n]) morceaux.push(C.legendes[n]);
  if (T.notes && T.notes[n]) morceaux.push(T.notes[n]);
  return [
    new Paragraph({ bidirectional: true, alignment: AlignmentType.RIGHT, spacing: { before: 240, after: 0 }, keepNext: true,
      shading: { type: ShadingType.CLEAR, color: "auto", fill: K.vert }, border: { right: { style: BorderStyle.SINGLE, size: 24, color: K.orFilet, space: 6 } },
      children: runs(`بطاقة ${NOMS[n]}`, { size: 26, bold: true, color: K.blanc }) }),
    tableau(L, rows),
    para(morceaux.join(" "), { align: AlignmentType.JUSTIFIED, before: 100, after: 120 }),
  ];
}

// ----------------------------------------------------------------- IV. accessibilité
function accessibiliteSites() {
  const SEUIL = C.sites.seuil_acces == null ? 100 : C.sites.seuil_acces;
  const L = [446, 2444, 1822, 893, 891, 986, 988, 1083, 1247];   // largeurs du rapport 0004 validé
  const ent = ["م", "القطاع", "الموقع", "عدد الاختبارات", "الإتاحة الإجمالية", "الإتاحة في أوقات الذروة", "متوسط زمن الاستجابة", "أفق شهادة الأمان", "ملاحظات"];
  const lignes = [{ entete: true, cellules: ent.map((e, i) => cellule(e, L[i], { fond: K.marine, color: K.blanc, bold: true, size: 15 })) }];
  for (let n = 1; n <= 32; n++) {
    const a = acc(n);
    let v;
    if (!a) v = [String(n), NOMS[n], "لا موقع", "-", "-", "-", "-", "-", "-"];
    else if (a.ecartee) v = [String(n), NOMS[n], a.domaine, GM, GM, GM, GM, GM, GM];
    else if (!a.tests) v = [String(n), NOMS[n], a.domaine, "0", "غير مقيس", "غير مقيس", "-", "-", "-"];
    else {
      const ex = a.certificat_expire ? dateChiffres(a.certificat_expire)
        : a.https === "absent" ? "لا HTTPS" : a.https === "invalide" ? "شهادة غير صالحة" : "-";
      const obs = a.redirection ? `يحيل إلى ${a.redirection.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")}` : a.maintenance ? "صيانة" : a.accessibilite < SEUIL ? "أعطال" : a.accessibilite < 100 ? "انقطاع عابر" : "-";
      v = [String(n), NOMS[n], a.domaine, String(a.tests), pct(a.accessibilite), a.accessibilite_pointe == null ? "-" : pct(a.accessibilite_pointe),
        a.temps_moyen_s == null ? "-" : `${String(a.temps_moyen_s).replace(".", ",")} ث`, ex, obs];
    }
    lignes.push({ cellules: v.map((x, i) => cellule(x, L[i], { size: 15, align: i === 1 ? AlignmentType.RIGHT : AlignmentType.CENTER })) });
  }
  const h = C.sites.heures_mesurees;
  const pm = C.sites.premiere_mesure;   // première mesure de la semaine : si elle est tardive, la période manquante est signalée
  const debutMesure = pm ? new Date(pm.replace(" ", "T") + "Z") : null;
  const retard = debutMesure && (debutMesure - dt(debut)) > 2 * 3600 * 1000;
  return [
    bandeau("رابعا: إتاحة المواقع الإلكترونية للقطاعات"),
    para("تُختبر إتاحة المواقع الإلكترونية المؤسسية للقطاعات كل ساعة طوال أيام الأسبوع، وتُحسب لها نسبة إتاحة إجمالية، ونسبة خاصة بوقتي الذروة: الساعة العاشرة صباحا والساعة الثامنة مساء.", { align: AlignmentType.JUSTIFIED }),
    para("يُعد الموقع متاحا إذا عرض صفحته الرئيسية في أقل من 25 ثانية، وغير متاح ما دام خاضعا للصيانة.", { align: AlignmentType.JUSTIFIED }),
    ...(SEUIL < 100 ? [para(`لا يُحتسب الموقع ضمن المواقع التي تواجه مشاكل في الوصول إلا إذا قلت نسبة إتاحته الإجمالية عن ${pct(SEUIL)}، أي إذا تعذر الوصول إليه أربع ساعات أو أكثر خلال أسبوع قياس كامل؛ أما الانقطاعات الأقصر فتظهر في نسبة الإتاحة، ويشير إليها الجدول بعبارة «انقطاع عابر».`, { align: AlignmentType.JUSTIFIED })] : []),
    para("تعد الملاحظات التالية معلومات عامة يمكن لأي زائر التحقق منها، ولا تتضمن أي اختبار أمني.", { align: AlignmentType.JUSTIFIED }),
    para(retard
      ? `بدأ رصد إتاحة المواقع الإلكترونية يوم ${dateLongue(pm.slice(0, 10))} عند الساعة ${pm.slice(11, 16)}؛ لذا تغطي نسب الإتاحة في هذا العدد ${nombreNom(h, "ساعة")} من أصل 168 ساعة، ولا تشمل منشورات الفترة السابقة إلا ما حدد الموقع تاريخ نشره.`
      : `شمل القياس في هذا العدد ${nombreNom(h, "ساعة")} من أصل 168 ساعة في الأسبوع.`, { align: AlignmentType.JUSTIFIED }),
    tableau(L, lignes),
    // Notes sous le tableau, comme dans le rapport 1
    ...["المصدر: قياسات صفحات المواقع الرئيسية على رأس كل ساعة."]
      .map((s, i) => para(s, { size: 16, color: K.gris, align: AlignmentType.JUSTIFIED, before: i ? 0 : 80, after: 40 })),
  ];
}

// ----------------------------------------------------------------- annexe et feuille de route
function annexe() {
  const puces = [
    "الأسبوع المرجعي من الجمعة 00:00 إلى الخميس 23:59.",
    "المتابعون: يتم جرد العدد الدقيق لحظة إغلاق الأسبوع؛ وتحسب التغيرات بالأرقام فقط دون أي وصف تقييمي.",
    "التفاعل: يعني مجموع ردود الفعل والتعليقات والمشاركات.",
    "نسبة التفاعل لكل منشور = تفاعلاته مقسومة على عدد متابعي الصفحة عند الإغلاق. ويعرض وسيط هذه النسب.",
    "القيمة «المؤقتة» مقيسة عند إغلاق الأسبوع.",
    "القيمة «النهائية» مقيسة بعد ستة أيام من النشر، وهي المعتمدة في المقارنة بين الأسابيع.",
    "الإنتاج: يعد المنشور الصادر باللغتين منشورا واحدا، ويُذكر ازدواج اللغة بوصفه مؤشرا نوعيا. وتحتسب أيام عدم النشر على كل القنوات مجتمعة (فيسبوك + الموقع).",
    "تأريخ منشورات المواقع الإلكترونية يعتمد التاريخ الذي يحدده الموقع نفسه، وعند غيابه يُعتمد وقت أول رصد للمنشور، إذ يتم الرصد على رأس كل ساعة.",
    "التغطيات: الأخبار المنشورة على المواقع الإخبارية الموريتانية الخاصة عن نشاط القطاع خلال الأسبوع؛ ويعد الخبر الواحد تغطية واحدة لكل موقع.",
    "الأنشطة المشتركة: النشاط الذي ينفذه قطاعان أو أكثر بشكل تشاركي. تُحتسب تغطياته مرة واحدة في جدول الأنشطة المشتركة، وتعرض في بطاقة كل قطاع معني منفصلة عن تغطيات أنشطته المنفردة، دون أن تُجمع معها. ويُعد إجمالي التغطيات في الملخص كل تغطية مرة واحدة، ولو تعلقت بأكثر من قطاع.",
    "لا يستخدم التقرير معطيات ناجمة عن «القيمة الإعلانية المعادلة»، انسجاما مع مبادئ برشلونة 4.0 الصادرة عن الرابطة الدولية لقياس الاتصال وتقييمه.",
    "يتم جمع البيانات من مصادر متاحة للعموم.",
    "«ناقصة»: تعني عدم رصد المعطى لهذا الأسبوع.",
    "«غ.م»: يعني أن المعطى غير متاح أو أن القناة غير موجودة.",
    "التغير الأسبوعي: الفرق بين قيمة الأسبوع والقيمة المنشورة في التقرير السابق. والتغير التراكمي: الفرق مع قيمة أسبوع الأساس، من 04 إلى 10 دجمبر 2026، وهو أول أسبوع شمله الرصد بقنواته الثلاث، وقد أعيد احتسابها وفق قواعد الاحتساب الحالية؛ وتقارن التفاعلات النهائية بالقيم النهائية لذلك الأسبوع. ويُعبَّر عن تغير عدد المتابعين بالنسبة المئوية، وعن تغير نسبة إتاحة الموقع ووسيط نسبة التفاعل بالنقاط المئوية. ويشمل التغير التراكمي للتغطيات أثر تعديلات قواعد الاحتساب المبيَّنة في الأعداد السابقة.",
    "«لا منشورات»: يعني أن البحث لم يرصد أي منشور.",
    "«لا ينطبق»: تعني أن المؤشر لا يخص السطر المعني (كالاجتماع الأسبوعي لمجلس الوزراء)، أو أن التغير لا يُحسب (كالتفاعلات المؤقتة التي لا تكتمل إلا بعد ستة أيام من النشر).",
  ];
  const L = [1600, 6800, 2400];
  const feuille = [["التقرير 11", "قنوات يوتيوب المؤسسية، والملفات المؤسسية القطاعية على موسوعة ويكيبيديا الحرة", 10],
    ["التقرير 21", "الحضور المؤسسي على تيك توك ولينكدين", 20], ["التقرير 31", "الحضور المؤسسي على موسوعة غروكيبيديا", 30],
    ["التقرير 41", "الحضور المؤسسي على الموسوعة الصينية بايدو بايكي (Baidu Baike)، نظرا للأهمية المتزايدة لجمهورية الصين الشعبية في العلاقات الدولية والاقتصادية والاستثمارية", 40],
    ["التقرير 42", "استقرار التقرير على صيغته النهائية", 41]];
  const reste = (k) => `بعد ${nombreNom(k - numeroCourt, "تقرير")}`;
  return [
    bandeau("ملحق: المنهجية"),
    ...puces.map((s) => new Paragraph({ bidirectional: true, alignment: AlignmentType.JUSTIFIED, spacing: { after: 100, line: 300 }, numbering: { reference: "puces", level: 0 }, children: runs(s) })),
    sautPage(),
    bandeau("خارطة طريق توسيع الرصد"),
    para("سيتوسع الرصد تدريجيا وفق الخارطة المعلنة في التقرير صفر (27 نوفمبر 2026).", { after: 200 }),
    tableau(L, [{ entete: true, cellules: ["ابتداء من", "القنوات المضافة إلى الرصد الأسبوعي", "الوضع عند هذا العدد"].map((e, i) => cellule(e, L[i], { fond: K.marine, color: K.blanc, bold: true })) },
      ...feuille.map(([a, b, k]) => ({ cellules: [cellule(a, L[0], { fond: K.fond1, bold: true }), cellule(b, L[1], { align: AlignmentType.RIGHT }), cellule(reste(k + 1), L[2])] }))]),
  ];
}

// ----------------------------------------------------------------- assemblage
const enTete = new Header({ children: [
  ...(ESSAI ? [para("نسخة تجريبية، ليست للإرسال", { size: 22, bold: true, color: K.rouge, align: AlignmentType.CENTER, after: 40 })] : []),
  para(`التقرير الأسبوعي لرصد الحضور الرقمي المؤسسي - ${PERIODE}`, { size: 16, color: K.gris, align: AlignmentType.LEFT })] });
const piedPage = new Footer({ children: [new Paragraph({ bidirectional: true, alignment: AlignmentType.CENTER, children: [
  ...runs(`العدد ${numeroCourt} - الصفحة `, { size: 16, color: K.gris }),
  new TextRun({ children: [PageNumber.CURRENT], size: 16, color: K.gris, font: { ascii: FR, hAnsi: FR, cs: AR } })] })] });
const marges = { top: 1000, bottom: 900, left: 900, right: 900, header: 400, footer: 400 };
const page = { size: { width: 11906, height: 16838 }, margin: marges };

const corps = [...resume(), sautPage(), ...comparatif(), sautPage(), bandeau("ثالثا: بطاقات القطاعات")];
for (let n = 1; n <= 32; n++) corps.push(...carte(n));
corps.push(sautPage(), ...accessibiliteSites(), sautPage(), ...annexe());

const doc = new Document({
  creator: "Monitoring hebdomadaire", title: `التقرير الأسبوعي لرصد الحضور الرقمي المؤسسي ${C.numero}`,
  description: `Généré par generer_rapport.js v${VERSION} à partir de ${C.programme}`,
  styles: { default: { document: { run: { font: { ascii: FR, hAnsi: FR, cs: AR }, size: 22, color: K.encre } } } },
  numbering: { config: [{ reference: "puces", levels: [{ level: 0, format: "bullet", text: "•", alignment: AlignmentType.RIGHT,
    style: { run: { font: FR, color: K.puce }, paragraph: { indent: { right: 360, hanging: 260 } } } }] }] },
  sections: [
    { properties: { page: { size: page.size, margin: { top: 1440, bottom: 900, left: 900, right: 900 } } }, children: pageGarde() },
    { properties: { page }, headers: { default: enTete }, footers: { default: piedPage }, children: corps },
  ],
});
Packer.toBuffer(doc).then((b) => { fs.writeFileSync(fSortie, b); console.log(`Rapport écrit : ${fSortie}`); });
