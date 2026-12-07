const puppeteer = require('puppeteer');
const fs = require('fs');
const path = require('path');

// 輔助函數：強制刪除字串中的任何網址及多餘空白
function cleanText(text) {
  if (!text) return '';
  return text
    .replace(/https?:\/\/[^\s]+/g, '') // 刪除所有 http/https 網址
    .replace(/\s+/g, ' ')              // 將多個空格合併為一個
    .trim();
}

async function generateImages() {
  const newsData = JSON.parse(process.env.NEWS_DATA || '[]');
  const headerTitle = process.env.HEADER_TITLE || '今日AI財經快報';
  const date = new Date().toLocaleDateString('zh-HK', { timeZone: 'Asia/Hong_Kong', year: 'numeric', month: '2-digit', day: '2-digit' }).replace(/\//g, '-'); 
  
  const outputDir = path.join(__dirname, '..', 'ig-output');
  if (!fs.existsSync(outputDir)) {
    fs.mkdirSync(outputDir, { recursive: true });
  }
  
  const templatePath = path.join(__dirname, '..', 'ig-template.html');
  const template = fs.readFileSync(templatePath, 'utf-8');
  
  const browser = await puppeteer.launch({
    headless: 'new',
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage']
  });
  
  const page = await browser.newPage();
  await page.setViewport({ width: 1080, height: 1920, deviceScaleFactor: 2 });
  
  let html = template
    .replace(/\{\{DATE\}\}/g, date)
    .replace(/\{\{HEADER_TITLE\}\}/g, headerTitle);
  
  // 🌟 替換時呼叫 cleanText 函數，保證唔會有網址漏網
  for (let i = 1; i <= 5; i++) {
    const item = newsData[i - 1] || {};
    const cleanPoint = cleanText(item.point) || '暫無數據';
    const cleanDetail = cleanText(item.detail) || '';
    
    html = html.replace(new RegExp(`\\{\\{POINT_${i}\\}\\}`, 'g'), cleanPoint);
    html = html.replace(new RegExp(`\\{\\{DETAIL_${i}\\}\\}`, 'g'), cleanDetail);
  }
  
  try {
    await page.setContent(html, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await new Promise(resolve => setTimeout(resolve, 500));
    
    await page.screenshot({ path: path.join(outputDir, 'summary.png'), type: 'png' });
    console.log(`✅ 生成 Story 圖片成功 (已自動清理網址)`);
  } catch (err) {
    console.error('❌ 生成失敗：', err.message);
  }
  
  await browser.close();
}

generateImages().catch(err => {
  console.error('❌ 錯誤：', err);
  process.exit(1);
});
