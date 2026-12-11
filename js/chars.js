/* ── 16종 MBTI 캐릭터 SVG 일러스트 (치비 스타일) ──
   viewBox: 0 0 100 130  /  head: cx=50 cy=61 r=28
   공통 부품(얼굴·머리·옷·소품)을 조합해 만들어 그림체가 통일됩니다.
   각 유형의 헤어·의상·소품이 성격 특성을 반영합니다.
*/
const CHARS = (() => {
  const SKIN = '#FFE4CF', SKIN_SH = '#F6CBB0', INK = '#3B2F3A', BLUSH = '#FF9FA8';

  /* ── 머리카락: back(머리 뒤) / front(앞머리) ── */
  const HAIR = {
    short: c => ({ back: '', front:
      `<path d="M21,62 Q19,30 50,29 Q81,30 79,62 Q77,49 70,45 Q60,50 46,45 Q36,42 28,48 Q23,53 21,62Z" fill="${c}"/>` }),
    side: c => ({ back: '', front:
      `<path d="M21,63 Q18,30 50,29 Q82,30 79,63 Q76,47 66,42 Q52,52 30,44 Q24,50 21,63Z" fill="${c}"/>
       <path d="M34,39 Q48,42 62,35" stroke="#fff" stroke-opacity=".18" stroke-width="2.5" fill="none" stroke-linecap="round"/>` }),
    messy: c => ({ back: '', front:
      `<path d="M21,62 Q18,30 50,29 Q82,30 79,62 Q77,50 72,46 L68,51 L64,44 L57,50 L52,43 L45,50 L40,44 L34,50 L30,46 Q24,52 21,62Z" fill="${c}"/>
       <path d="M50,30 Q52,20 60,22 Q55,25 55,31Z" fill="${c}"/>` }),
    spiky: c => ({ back: '', front:
      `<path d="M21,62 Q19,34 30,30 L33,21 L40,28 L47,18 L53,27 L61,19 L64,29 L72,26 Q81,36 79,62 Q76,48 68,45 Q55,50 42,45 Q30,46 21,62Z" fill="${c}"/>` }),
    curly: c => ({ back:
      `<g fill="${c}"><circle cx="24" cy="66" r="8"/><circle cx="76" cy="66" r="8"/><circle cx="26" cy="78" r="7"/><circle cx="74" cy="78" r="7"/></g>`, front:
      `<g fill="${c}"><circle cx="27" cy="46" r="9"/><circle cx="37" cy="36" r="10"/><circle cx="50" cy="32" r="10"/><circle cx="63" cy="36" r="10"/><circle cx="73" cy="46" r="9"/><circle cx="22" cy="57" r="7"/><circle cx="78" cy="57" r="7"/>
       <circle cx="40" cy="45" r="7"/><circle cx="52" cy="44" r="7"/><circle cx="63" cy="46" r="6"/></g>` }),
    long: c => ({ back:
      `<path d="M20,58 Q18,28 50,28 Q82,28 80,58 L82,104 Q82,110 76,110 L24,110 Q18,110 18,104Z" fill="${c}"/>`, front:
      `<path d="M21,64 Q18,30 50,29 Q82,30 79,64 Q78,50 72,44 Q62,48 50,42 Q38,48 28,44 Q22,50 21,64Z" fill="${c}"/>` }),
    bob: c => ({ back:
      `<path d="M19,60 Q17,28 50,28 Q83,28 81,60 L82,84 Q82,90 75,90 L25,90 Q18,90 18,84Z" fill="${c}"/>`, front:
      `<path d="M21,64 Q18,30 50,29 Q82,30 79,64 Q77,48 70,43 L28,43 Q23,48 21,64Z" fill="${c}"/>` }),
    bun: c => ({ back:
      `<circle cx="50" cy="25" r="11" fill="${c}"/>`, front:
      `<path d="M21,63 Q18,31 50,30 Q82,31 79,63 Q77,49 70,45 Q60,49 50,44 Q40,49 30,45 Q23,50 21,63Z" fill="${c}"/>` }),
    twin: c => ({ back:
      `<path d="M22,56 Q8,64 12,92 Q14,100 20,96 Q18,78 26,66Z" fill="${c}"/>
       <path d="M78,56 Q92,64 88,92 Q86,100 80,96 Q82,78 74,66Z" fill="${c}"/>`, front:
      `<path d="M21,63 Q18,30 50,29 Q82,30 79,63 Q77,49 70,45 Q60,49 50,44 Q40,49 30,45 Q23,50 21,63Z" fill="${c}"/>
       <circle cx="23" cy="54" r="3.5" fill="#FF8FA3"/><circle cx="77" cy="54" r="3.5" fill="#FF8FA3"/>` }),
    pony: c => ({ back:
      `<path d="M74,40 Q92,44 88,70 Q86,80 80,82 Q84,64 72,52Z" fill="${c}"/>`, front:
      `<path d="M21,63 Q18,30 50,29 Q82,30 79,63 Q76,48 66,43 Q50,50 34,43 Q24,49 21,63Z" fill="${c}"/>
       <circle cx="76" cy="42" r="3.2" fill="#FFD166"/>` }),
  };

  /* ── 눈 ── */
  const EYES = {
    round: `<g fill="${INK}"><ellipse cx="39" cy="65" rx="4.2" ry="5"/><ellipse cx="61" cy="65" rx="4.2" ry="5"/></g>
            <g fill="#fff"><circle cx="40.6" cy="63.2" r="1.7"/><circle cx="62.6" cy="63.2" r="1.7"/><circle cx="37.8" cy="67.2" r=".8"/><circle cx="59.8" cy="67.2" r=".8"/></g>`,
    happy: `<g stroke="${INK}" stroke-width="2.4" fill="none" stroke-linecap="round"><path d="M34.5,66 Q39,60.5 43.5,66"/><path d="M56.5,66 Q61,60.5 65.5,66"/></g>`,
    calm:  `<g fill="${INK}"><ellipse cx="39" cy="66" rx="4" ry="3.6"/><ellipse cx="61" cy="66" rx="4" ry="3.6"/></g>
            <g stroke="${INK}" stroke-width="1.6" stroke-linecap="round"><path d="M34,63 L44,63"/><path d="M56,63 L66,63"/></g>
            <g fill="#fff"><circle cx="40.4" cy="65" r="1.3"/><circle cx="62.4" cy="65" r="1.3"/></g>`,
    wink:  `<g fill="${INK}"><ellipse cx="39" cy="65" rx="4.2" ry="5"/></g><g fill="#fff"><circle cx="40.6" cy="63.2" r="1.7"/></g>
            <path d="M56.5,65.5 Q61,61 65.5,65.5" stroke="${INK}" stroke-width="2.4" fill="none" stroke-linecap="round"/>`,
  };

  /* ── 입 ── */
  const MOUTH = {
    smile: `<path d="M46,75 Q50,78.5 54,75" stroke="${INK}" stroke-width="1.8" fill="none" stroke-linecap="round"/>`,
    small: `<path d="M47.5,75.5 Q50,77 52.5,75.5" stroke="${INK}" stroke-width="1.7" fill="none" stroke-linecap="round"/>`,
    open:  `<path d="M45.5,74 Q50,74 54.5,74 Q54,80.5 50,80.5 Q46,80.5 45.5,74Z" fill="#B84A5A"/><path d="M47.5,78.6 Q50,77 52.5,78.6 Q51,80.3 50,80.3 Q49,80.3 47.5,78.6Z" fill="#FF8C9A"/>`,
    cat:   `<path d="M44.5,74.5 Q47.2,77.5 50,74.5 Q52.8,77.5 55.5,74.5" stroke="${INK}" stroke-width="1.7" fill="none" stroke-linecap="round"/>`,
    smirk: `<path d="M46,76 Q51,77.5 55,74" stroke="${INK}" stroke-width="1.8" fill="none" stroke-linecap="round"/>`,
  };

  /* ── 옷 ── */
  const OUTFIT = {
    suit: (c, a) => `<path d="M20,130 Q20,96 50,93 Q80,96 80,130Z" fill="${c}"/>
      <path d="M42,93 L50,108 L58,93 Q50,96 42,93Z" fill="#fff"/>
      <path d="M48.5,98 L51.5,98 L52.5,112 L50,115 L47.5,112Z" fill="${a}"/>`,
    sweater: (c, a) => `<path d="M20,130 Q20,96 50,93 Q80,96 80,130Z" fill="${c}"/>
      <path d="M40,94 Q50,103 60,94" stroke="${a}" stroke-width="4" fill="none" stroke-linecap="round"/>`,
    hoodie: (c, a) => `<path d="M20,130 Q20,96 50,93 Q80,96 80,130Z" fill="${c}"/>
      <path d="M34,96 Q50,106 66,96" stroke="${a}" stroke-width="5" fill="none" stroke-linecap="round"/>
      <g stroke="#fff" stroke-width="1.6" stroke-linecap="round"><path d="M45,103 L44,114"/><path d="M55,103 L56,114"/></g>`,
    collar: (c, a) => `<path d="M20,130 Q20,96 50,93 Q80,96 80,130Z" fill="${c}"/>
      <path d="M38,93 L50,101 L46,106Z M62,93 L50,101 L54,106Z" fill="${a}"/>
      <g fill="${a}"><circle cx="50" cy="110" r="1.4"/><circle cx="50" cy="118" r="1.4"/></g>`,
    dress: (c, a) => `<path d="M20,130 Q20,96 50,93 Q80,96 80,130Z" fill="${c}"/>
      <path d="M41,94 Q50,101 59,94" stroke="${a}" stroke-width="3.5" fill="none" stroke-linecap="round"/>
      <circle cx="50" cy="105" r="2.6" fill="${a}"/>`,
    overall: (c, a) => `<path d="M20,130 Q20,96 50,93 Q80,96 80,130Z" fill="${a}"/>
      <path d="M33,108 L67,108 L68,130 L32,130Z" fill="${c}"/>
      <g stroke="${c}" stroke-width="4" stroke-linecap="round"><path d="M36,97 L36,108"/><path d="M64,97 L64,108"/></g>
      <g fill="#FFD166"><circle cx="36" cy="109" r="2"/><circle cx="64" cy="109" r="2"/></g>`,
  };

  /* ── 소품 (오른쪽 위 배지) ── */
  const PROP = {
    chess: c => `<path d="M85,9 a4,4 0 1,1 -0.1,0Z M82,16 L88,16 L89.5,24 L80.5,24Z M79,24 L91,24 L91,27 L79,27Z" fill="${c}"/>`,
    bulb: c => `<circle cx="85" cy="15" r="7" fill="#FFD966"/><rect x="82" y="21" width="6" height="4" rx="1" fill="#B9A27A"/>
      <g stroke="#FFD966" stroke-width="1.6" stroke-linecap="round"><path d="M73,10 L75.5,11.5"/><path d="M97,10 L94.5,11.5"/><path d="M85,3 L85,5"/></g>`,
    flag: c => `<path d="M80,6 L80,28" stroke="#8A7A8A" stroke-width="2" stroke-linecap="round"/><path d="M81,7 L95,11 L81,16Z" fill="${c}"/>`,
    chat: c => `<path d="M74,8 h20 a4,4 0 0 1 4,4 v9 a4,4 0 0 1 -4,4 h-12 l-5,4 v-4 h-3 a4,4 0 0 1 -4,-4 v-9 a4,4 0 0 1 4,-4Z" fill="#fff" stroke="${c}" stroke-width="1.6"/>
      <g fill="${c}"><circle cx="79" cy="16.5" r="1.6"/><circle cx="84" cy="16.5" r="1.6"/><circle cx="89" cy="16.5" r="1.6"/></g>`,
    book: c => `<path d="M73,10 Q79,8 85,11 Q91,8 97,10 L97,25 Q91,23 85,26 Q79,23 73,25Z" fill="#fff" stroke="${c}" stroke-width="1.6" stroke-linejoin="round"/>
      <path d="M85,11 L85,26" stroke="${c}" stroke-width="1.4"/>`,
    heart: c => `<path d="M85,26 C74,18 75,9 80.5,9 C83,9 85,11 85,13 C85,11 87,9 89.5,9 C95,9 96,18 85,26Z" fill="${c}"/>`,
    sparkle: c => `<path d="M85,5 Q86.5,13 94,15 Q86.5,17 85,25 Q83.5,17 76,15 Q83.5,13 85,5Z" fill="${c}"/><circle cx="76" cy="26" r="2" fill="${c}" opacity=".6"/>`,
    star: c => `<path d="M85,5 L88,12 L95.5,12.5 L89.7,17.3 L91.6,24.6 L85,20.6 L78.4,24.6 L80.3,17.3 L74.5,12.5 L82,12Z" fill="${c}" stroke-linejoin="round"/>`,
    clipboard: c => `<rect x="76" y="7" width="17" height="21" rx="3" fill="#fff" stroke="${c}" stroke-width="1.6"/><rect x="80.5" y="5" width="8" height="4" rx="1.5" fill="${c}"/>
      <g stroke="${c}" stroke-width="1.4" stroke-linecap="round"><path d="M80,15 L89,15"/><path d="M80,19 L89,19"/><path d="M80,23 L86,23"/></g>`,
    check: c => `<circle cx="85" cy="16" r="10" fill="#fff" stroke="${c}" stroke-width="1.8"/><path d="M80,16 L84,20 L91,12" stroke="${c}" stroke-width="2.6" fill="none" stroke-linecap="round" stroke-linejoin="round"/>`,
    cup: c => `<path d="M76,13 L92,13 L90,26 Q90,28 88,28 L80,28 Q78,28 78,26Z" fill="#fff" stroke="${c}" stroke-width="1.6"/><path d="M92,16 Q97,16 96,20 Q95,23 91,23" stroke="${c}" stroke-width="1.6" fill="none"/>
      <g stroke="${c}" stroke-width="1.3" stroke-linecap="round" opacity=".6"><path d="M81,10 Q80,7 82,5"/><path d="M86,10 Q85,7 87,5"/></g>`,
    wrench: c => `<path d="M78,27 L88,14" stroke="${c}" stroke-width="3.4" stroke-linecap="round"/><path d="M86,7 a7,7 0 1,0 7,7 l-4,1 l-3,-3 l1,-4Z" fill="${c}"/>`,
    palette: c => `<path d="M85,6 C95,6 98,14 96,18 C94,21 90,18 88,21 C86,24 90,27 85,27 C77,27 73,21 74,15 C75,9 80,6 85,6Z" fill="#fff" stroke="#C9A88A" stroke-width="1.4"/>
      <circle cx="80" cy="13" r="2" fill="#FF6B6B"/><circle cx="86" cy="11" r="2" fill="#4D96FF"/><circle cx="91" cy="14" r="2" fill="#6BCB77"/><circle cx="79" cy="20" r="2" fill="#FFD93D"/>`,
    bolt: c => `<path d="M88,4 L77,18 L84,18 L81,29 L93,14 L86,14Z" fill="${c}" stroke-linejoin="round"/>`,
    music: c => `<path d="M80,24 L80,9 L94,6 L94,21" stroke="${c}" stroke-width="2" fill="none" stroke-linejoin="round"/><ellipse cx="77.5" cy="24" rx="3.5" ry="2.8" fill="${c}"/><ellipse cx="91.5" cy="21" rx="3.5" ry="2.8" fill="${c}"/>`,
  };

  const GLASSES = `<g fill="none" stroke="${INK}" stroke-width="1.6"><circle cx="39" cy="65" r="7.5"/><circle cx="61" cy="65" r="7.5"/><path d="M46.5,64 Q50,62 53.5,64"/></g>`;

  function make(o) {
    const hair = HAIR[o.hair](o.hairColor);
    return `<svg viewBox="0 0 100 130" xmlns="http://www.w3.org/2000/svg">
<rect width="100" height="130" rx="14" fill="${o.bg}"/>
<circle cx="18" cy="22" r="10" fill="#fff" opacity=".45"/><circle cx="12" cy="40" r="4" fill="#fff" opacity=".35"/>
${hair.back}
${OUTFIT[o.outfit](o.outfitColor, o.accent)}
<circle cx="22" cy="66" r="5" fill="${SKIN}"/><circle cx="78" cy="66" r="5" fill="${SKIN}"/>
<circle cx="50" cy="61" r="28" fill="${SKIN}"/>
<path d="M30,82 Q50,92 70,82 Q50,94 30,82Z" fill="${SKIN_SH}" opacity=".5"/>
${hair.front}
${EYES[o.eyes]}
${o.glasses ? GLASSES : ''}
<ellipse cx="32" cy="73" rx="4.5" ry="2.6" fill="${BLUSH}" opacity=".55"/>
<ellipse cx="68" cy="73" rx="4.5" ry="2.6" fill="${BLUSH}" opacity=".55"/>
${MOUTH[o.mouth]}
${PROP[o.prop](o.propColor)}
</svg>`;
  }

  /* 그룹 배경: NT 보라 / NF 초록 / SJ 파랑 / SP 분홍 */
  const NT = '#ECE6FF', NF = '#E4F4E6', SJ = '#E2EEFB', SP = '#FDE7EA';
  const T = {
    /* NT 분석가 */
    INTJ: { bg: NT, hair: 'side',  hairColor: '#2B2238', eyes: 'calm',  mouth: 'smirk', outfit: 'suit',    outfitColor: '#3D3F73', accent: '#8B6FE0', prop: 'chess',   propColor: '#8B6FE0' },
    INTP: { bg: NT, hair: 'messy', hairColor: '#6B4A35', eyes: 'round', mouth: 'small', outfit: 'hoodie',  outfitColor: '#7FB8A6', accent: '#5E9C88', prop: 'bulb',    propColor: '#FFD966', glasses: true },
    ENTJ: { bg: NT, hair: 'short', hairColor: '#2B2238', eyes: 'calm',  mouth: 'smile', outfit: 'suit',    outfitColor: '#4B3F6B', accent: '#E0607A', prop: 'flag',    propColor: '#E0607A' },
    ENTP: { bg: NT, hair: 'spiky', hairColor: '#A86F45', eyes: 'wink',  mouth: 'open',  outfit: 'sweater', outfitColor: '#9C8CD8', accent: '#fff',    prop: 'chat',    propColor: '#9C7BE8' },
    /* NF 외교관 */
    INFJ: { bg: NF, hair: 'long',  hairColor: '#3A2A2E', eyes: 'calm',  mouth: 'small', outfit: 'sweater', outfitColor: '#6FAF94', accent: '#fff',    prop: 'book',    propColor: '#4E9A7A' },
    INFP: { bg: NF, hair: 'bob',   hairColor: '#8A5A3C', eyes: 'round', mouth: 'cat',   outfit: 'dress',   outfitColor: '#B9A3E3', accent: '#fff',    prop: 'heart',   propColor: '#FF8FA3' },
    ENFJ: { bg: NF, hair: 'bun',   hairColor: '#6B4330', eyes: 'happy', mouth: 'open',  outfit: 'collar',  outfitColor: '#F28C7A', accent: '#fff',    prop: 'sparkle', propColor: '#F5B841' },
    ENFP: { bg: NF, hair: 'twin',  hairColor: '#D9894E', eyes: 'round', mouth: 'open',  outfit: 'hoodie',  outfitColor: '#F7C948', accent: '#F09A3E', prop: 'star',    propColor: '#F7C948' },
    /* SJ 관리자 */
    ISTJ: { bg: SJ, hair: 'side',  hairColor: '#2B2238', eyes: 'calm',  mouth: 'small', outfit: 'suit',    outfitColor: '#3E6BA8', accent: '#2A3F66', prop: 'clipboard', propColor: '#3E6BA8', glasses: true },
    ISFJ: { bg: SJ, hair: 'bob',   hairColor: '#6B4330', eyes: 'happy', mouth: 'smile', outfit: 'sweater', outfitColor: '#7FAEE0', accent: '#fff',    prop: 'cup',     propColor: '#6E9BD1' },
    ESTJ: { bg: SJ, hair: 'short', hairColor: '#2B2238', eyes: 'round', mouth: 'smile', outfit: 'suit',    outfitColor: '#454B66', accent: '#4D86D9', prop: 'check',   propColor: '#3FAE6A' },
    ESFJ: { bg: SJ, hair: 'curly', hairColor: '#7A4B30', eyes: 'happy', mouth: 'open',  outfit: 'collar',  outfitColor: '#E8A87C', accent: '#fff',    prop: 'heart',   propColor: '#FF8FA3' },
    /* SP 탐험가 */
    ISTP: { bg: SP, hair: 'messy', hairColor: '#2B2238', eyes: 'calm',  mouth: 'small', outfit: 'hoodie',  outfitColor: '#5B5F73', accent: '#3E4152', prop: 'wrench',  propColor: '#8A8FA3' },
    ISFP: { bg: SP, hair: 'pony',  hairColor: '#8A5A3C', eyes: 'round', mouth: 'cat',   outfit: 'overall', outfitColor: '#8FBF9F', accent: '#FFF4E0', prop: 'palette', propColor: '#C9A88A' },
    ESTP: { bg: SP, hair: 'spiky', hairColor: '#4A3226', eyes: 'wink',  mouth: 'open',  outfit: 'hoodie',  outfitColor: '#E86A5C', accent: '#C24E44', prop: 'bolt',    propColor: '#F5B841' },
    ESFP: { bg: SP, hair: 'long',  hairColor: '#B5562E', eyes: 'happy', mouth: 'open',  outfit: 'dress',   outfitColor: '#5CC2B5', accent: '#fff',    prop: 'music',   propColor: '#E0607A' },
  };

  const out = {};
  for (const [k, o] of Object.entries(T)) out[k] = make(o);
  return out;
})();
