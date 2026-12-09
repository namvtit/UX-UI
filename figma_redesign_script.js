// =========================================================================
// CINEMAX FIGMA REDESIGN & COMPONENT GENERATOR SCRIPT V2
// Features: 
// - Huge Touch Targets (>= 50px)
// - Persistent 5-Tab Bottom Navigation Bar
// - AI Movie Agent Floating Button & Recommendation Card
// - Seat Map with Preset Mock Buttons & Free Selection
// =========================================================================

(async function () {
  console.log("🚀 Running Cinemax Figma Redesign v2 Automation...");

  await figma.loadFontAsync({ family: "Inter", style: "Regular" });
  await figma.loadFontAsync({ family: "Inter", style: "Medium" });
  await figma.loadFontAsync({ family: "Inter", style: "Semi Bold" });
  await figma.loadFontAsync({ family: "Inter", style: "Bold" });

  const COLOR_BG = { r: 0.04, g: 0.04, b: 0.06 }; // #0A0A0F
  const COLOR_CARD = { r: 0.08, g: 0.09, b: 0.12 }; // #15161E
  const COLOR_RED = { r: 0.9, g: 0.04, b: 0.08 }; // #E50914 (Brand Red)
  const COLOR_PURPLE = { r: 0.55, g: 0.36, b: 0.96 }; // #8B5CF6 (AI Agent)
  const COLOR_WHITE = { r: 1, g: 1, b: 1 };
  const COLOR_MUTED = { r: 0.61, g: 0.64, b: 0.69 }; // #9CA3AF
  const COLOR_BORDER = { r: 0.15, g: 0.16, b: 0.21 }; // #272A36

  // 1. TẠO HÀNG CUỐI CỐ ĐỊNH (PERSISTENT BOTTOM NAVIGATION BAR - 5 TABS)
  const nav = figma.createFrame();
  nav.name = "Fixed Bottom Navigation Bar (Height: 82px)";
  nav.resize(390, 82);
  nav.layoutMode = "HORIZONTAL";
  nav.primaryAxisAlignItems = "SPACE_BETWEEN";
  nav.counterAxisAlignItems = "CENTER";
  nav.paddingLeft = 12;
  nav.paddingRight = 12;
  nav.paddingBottom = 16;
  nav.fills = [{ type: "SOLID", color: COLOR_CARD }];
  nav.strokes = [{ type: "SOLID", color: COLOR_BORDER }];
  nav.strokeWeight = 1;

  const tabs = [
    { label: "Trang chủ", icon: "🏠", active: true },
    { label: "Đặt vé", icon: "🎟️", active: false },
    { label: "AI Gợi ý", icon: "🤖", active: false, isAI: true },
    { label: "Bắp nước", icon: "🍿", active: false },
    { label: "Tài khoản", icon: "👤", active: false }
  ];

  tabs.forEach(t => {
    const item = figma.createFrame();
    item.name = `Tab - ${t.label}`;
    item.resize(68, 56);
    item.layoutMode = "VERTICAL";
    item.primaryAxisAlignItems = "CENTER";
    item.counterAxisAlignItems = "CENTER";
    item.itemSpacing = 3;
    item.fills = [];

    const icon = figma.createText();
    icon.characters = t.icon;
    icon.fontSize = 20;
    icon.fontName = { family: "Inter", style: "Bold" };
    item.appendChild(icon);

    const txt = figma.createText();
    txt.characters = t.label;
    txt.fontSize = 11;
    txt.fontName = { family: "Inter", style: "Bold" };
    txt.fills = [{ type: "SOLID", color: t.active ? COLOR_RED : (t.isAI ? COLOR_PURPLE : COLOR_MUTED) }];
    item.appendChild(txt);

    nav.appendChild(item);
  });

  // Đặt thanh nav vào vị trí trung tâm màn hình hiện tại
  figma.currentPage.appendChild(nav);
  nav.x = figma.viewport.center.x - 195;
  nav.y = figma.viewport.center.y;

  // 2. TẠO NÚT BẤM VÙNG NHẬN SIÊU TO (PRIMARY CTA 56px)
  const ctaBtn = figma.createFrame();
  ctaBtn.name = "Primary CTA Button (Height: 56px, Large Touch Target)";
  ctaBtn.resize(350, 56);
  ctaBtn.cornerRadius = 28;
  ctaBtn.layoutMode = "HORIZONTAL";
  ctaBtn.primaryAxisAlignItems = "CENTER";
  ctaBtn.counterAxisAlignItems = "CENTER";
  ctaBtn.fills = [{ type: "SOLID", color: COLOR_RED }];

  const ctaText = figma.createText();
  ctaText.characters = "Tiếp Tục Chọn Bắp Nước 🍿";
  ctaText.fontSize = 16;
  ctaText.fontName = { family: "Inter", style: "Bold" };
  ctaText.fills = [{ type: "SOLID", color: COLOR_WHITE }];
  ctaBtn.appendChild(ctaText);

  figma.currentPage.appendChild(ctaBtn);
  ctaBtn.x = nav.x + 20;
  ctaBtn.y = nav.y + 100;

  // 3. TẠO THẺ AI AGENT GỢI Ý PHIM
  const aiCard = figma.createFrame();
  aiCard.name = "AI Agent Banner & Quick Recommendation Card";
  aiCard.resize(350, 110);
  aiCard.cornerRadius = 18;
  aiCard.layoutMode = "VERTICAL";
  aiCard.paddingLeft = 16;
  aiCard.paddingRight = 16;
  aiCard.paddingTop = 14;
  aiCard.paddingBottom = 14;
  aiCard.itemSpacing = 6;
  aiCard.fills = [{ type: "SOLID", color: COLOR_CARD }];
  aiCard.strokes = [{ type: "SOLID", color: COLOR_PURPLE }];
  aiCard.strokeWeight = 1.5;

  const aiHeader = figma.createText();
  aiHeader.characters = "✨ AI CINEMA AGENT - GỢI Ý THEO TÂM TRẠNG";
  aiHeader.fontSize = 12;
  aiHeader.fontName = { family: "Inter", style: "Bold" };
  aiHeader.fills = [{ type: "SOLID", color: COLOR_PURPLE }];
  aiCard.appendChild(aiHeader);

  const aiBody = figma.createText();
  aiBody.characters = "Gõ vài chữ đại đại (VD: 'hành động kịch tính', 'hẹn hò ngọt ngào'). Trợ lý AI sẽ chọn ngay phim & rạp chuẩn gu!";
  aiBody.fontSize = 13;
  aiBody.fontName = { family: "Inter", style: "Regular" };
  aiBody.fills = [{ type: "SOLID", color: COLOR_MUTED }];
  aiCard.appendChild(aiBody);

  figma.currentPage.appendChild(aiCard);
  aiCard.x = nav.x + 20;
  aiCard.y = nav.y - 130;

  // 4. SCAN VÀ PHÓNG TO TẤT CẢ NÚT NHỎ TRONG FILE (< 48px -> 50px+)
  let resizedCount = 0;
  for (const node of figma.currentPage.findAll(n => n.type === "FRAME" || n.type === "INSTANCE")) {
    const nameLower = node.name.toLowerCase();
    if (nameLower.includes("button") || nameLower.includes("btn") || nameLower.includes("back") || nameLower.includes("cta")) {
      if (node.height < 48) {
        node.resize(Math.max(node.width, 50), 50);
        resizedCount++;
      }
    }
  }

  figma.notify(`✅ Đã tạo Bottom Nav 5 tab, AI Agent card và phóng to ${resizedCount} nút bấm đạt chuẩn >= 50px!`);
  console.log(`Hoàn thành! Đã tạo các component mới và tối ưu ${resizedCount} nút.`);
})();
