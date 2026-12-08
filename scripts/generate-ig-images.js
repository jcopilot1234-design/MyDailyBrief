const puppeteer = require('puppeteer');
const fs = require('fs');
const path = require('path');

// 輔助函數：刪除網址，並嚴格截斷字數（確保不出現 ... ）
function cleanText(text, maxLen) {
  if (!text) return '';
  let cleaned = text.replace(/https?:\/\/[^\s]+/g, '').replace(/🔗.*$/gm, '').trim();
  
  // 如果太長，切斷並補句號
  if (cleaned.length > maxLen) {
    let truncated = cleaned.substring(0, maxLen);
    let lastPunctuation = Math.max(truncated.lastIndexOf('。'), truncated.lastIndexOf('，'), truncated.lastIndexOf('！'), truncated.lastIndexOf('？'));
    if (lastPunctuation > maxLen - 10) {
      cleaned = truncated.substring(0, lastPunctuation + 1);
    } else {
      cleaned = truncated + '。';
    }
  }
  return cleaned;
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
  
  for (let i = 1; i <= 5; i++) {
    const item = newsData[i - 1] || {};
    // 🌟 出圖時，只保留 point 和 detail，強制清洗 URL，標題限 20 字，內文限 55 字（兩句）
    const cleanPoint = cleanText(item.point, 20) || '暫無數據';
    const cleanDetail = cleanText(item.detail, 55) || '';
    
    html = html.replace(new RegExp(`\\{\\{POINT_${i}\\}\\}`, 'g'), cleanPoint);
    html = html.replace(new RegExp(`\\{\\{DETAIL_${i}\\}\\}`, 'g'), cleanDetail);
  }
  
  try {
    await page.setContent(html, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await new Promise(resolve => setTimeout(resolve, 500));
    
    await page.screenshot({ path: path.join(outputDir, 'summary.png'), type: 'png' });
    console.log(`✅ 生成 Story 圖片成功 (已清理網址並限制字數)`);
  } catch (err) {
    console.error('❌ 生成失敗：', err.message);
  }
  
  await browser.close();
}

generateImages().catch(err => {
  console.error('❌ 錯誤：', err);
  process.exit(1);
});
