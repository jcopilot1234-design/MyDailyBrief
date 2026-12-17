const puppeteer = require('puppeteer');
const fs = require('fs');
const path = require('path');
const OpenCC = require('opencc-js');

const converter = OpenCC.Converter({ from: 'cn', to: 'hk' });
const FORBIDDEN_PHRASES = ['等待資料', '待補充', '暫無資料', '暫無新聞', '暫無數據'];

function toTraditionalHK(text) {
  if (!text) return '';
  let converted = converter(String(text));
  for (const phrase of FORBIDDEN_PHRASES) {
    converted = converted.split(phrase).join('');
  }
  return converted.replace(/https?:\/\/[^\s]+/g, '').replace(/🔗.*$/gm, '').trim();
}

function escapeHtml(text) {
  return String(text || '')
    .replace(/&/g, '&')
    .replace(/</g, '<')
    .replace(/>/g, '>')
    .replace(/"/g, '"');
}

function normalizeItems(rawData) {
  if (!Array.isArray(rawData)) return [];
  const items = [];

  for (const entry of rawData) {
    if (items.length >= 5) break;

    if (typeof entry === 'string') {
      const point = toTraditionalHK(entry);
      if (point) items.push({ point, detail: '' });
      continue;
    }

    if (entry && typeof entry === 'object') {
      const point = toTraditionalHK(entry.point || entry.title || entry.headline || '');
      const detail = toTraditionalHK(entry.detail || entry.summary || entry.body || '');
      if (point || detail) {
        items.push({ point: point || detail, detail: point ? detail : '' });
      }
    }
  }

  return items;
}

function buildNewsHtml(items) {
  if (!items.length) return '';
  return items
    .map((item, idx) => {
      const num = idx + 1;
      const pointHtml = escapeHtml(item.point);
      const detailHtml = item.detail
        ? `<div class="detail">${escapeHtml(item.detail)}</div>`
        : '';
      return `
        <div class="news-item">
          <div class="number">${num}</div>
          <div class="content">
            <div class="headline">${pointHtml}</div>
            ${detailHtml}
          </div>
        </div>
      `;
    })
    .join('\n');
}

async function generateImages() {
  let parsed = [];
  try {
    parsed = JSON.parse(process.env.NEWS_DATA || '[]');
  } catch (e) {
    parsed = [];
  }

  const items = normalizeItems(parsed);
  if (items.length === 0) {
    throw new Error('沒有有效新聞項目，已中止出圖（不會輸出等待資料或空白佔位）。');
  }

  const headerTitle = toTraditionalHK(process.env.HEADER_TITLE || '今日市場焦點速覽');
  const marketLabel = toTraditionalHK(process.env.MARKET_LABEL || 'MARKET BRIEF');
  const dateStr = new Date().toLocaleDateString('zh-HK', {
    timeZone: 'Asia/Hong_Kong',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  });

  const outputDir = path.join(__dirname, '..', 'ig-output');
  if (!fs.existsSync(outputDir)) {
    fs.mkdirSync(outputDir, { recursive: true });
  }

  const templatePath = path.join(__dirname, '..', 'ig-template.html');
  let html = fs.readFileSync(templatePath, 'utf-8');

  // 基本標題與日期
  html = html
    .replace(/\{\{DATE\}\}/g, escapeHtml(dateStr))
    .replace(/\{\{LABEL\}\}/g, escapeHtml(marketLabel))
    .replace(/\{\{HEADER_TITLE\}\}/g, escapeHtml(headerTitle))
    .replace(/\{\{NEWS_ITEMS\}\}/g, buildNewsHtml(items));

  // 逐條替換 {{POINT_1}} ~ {{POINT_5}} 及 {{DETAIL_1}} ~ {{DETAIL_5}}
  for (let i = 1; i <= 5; i++) {
    const item = items[i - 1];
    const pointVal = item ? escapeHtml(item.point) : '';
    const detailVal = item ? escapeHtml(item.detail) : '';
    html = html
      .replace(new RegExp(`\\{\\{POINT_${i}\\}\\}`, 'g'), pointVal)
      .replace(new RegExp(`\\{\\{DETAIL_${i}\\}\\}`, 'g'), detailVal);
  }

  const browser = await puppeteer.launch({
    headless: 'new',
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'],
  });

  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 1080, height: 1920, deviceScaleFactor: 2 });
    await page.setContent(html, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await new Promise((resolve) => setTimeout(resolve, 400));

    const outFile = path.join(outputDir, 'summary.png');
    await page.screenshot({ path: outFile, type: 'png', fullPage: true });
    console.log(`✅ 已生成 ${items.length} 則新聞高清圖片（繁體中文）：${outFile}`);
  } finally {
    await browser.close();
  }
}

generateImages().catch((err) => {
  console.error('❌ 出圖失敗：', err.message);
  process.exit(1);
});
