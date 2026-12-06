const puppeteer = require('puppeteer');
const fs = require('fs');
const path = require('path');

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
  // 2倍高清渲染
  await page.setViewport({ width: 1080, height: 1920, deviceScaleFactor: 2 });
  
  let html = template
    .replace(/\{\{DATE\}\}/g, date)
    .replace(/\{\{HEADER_TITLE\}\}/g, headerTitle);
  
  // 替換 5 個 Point 同 Detail
  for (let i = 1; i <= 5; i++) {
    const item = newsData[i - 1] || {};
    html = html.replace(new RegExp(`\\{\\{POINT_${i}\\}\\}`, 'g'), item.point || '暫無數據');
    html = html.replace(new RegExp(`\\{\\{DETAIL_${i}\\}\\}`, 'g'), item.detail || '');
  }
  
  try {
    await page.setContent(html, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await new Promise(resolve => setTimeout(resolve, 500));
    
    await page.screenshot({ path: path.join(outputDir, 'summary.png'), type: 'png' });
    console.log(`✅ 生成 5 則新聞的高清 Story 圖片成功`);
  } catch (err) {
    console.error('❌ 生成失敗：', err.message);
  }
  
  await browser.close();
}

generateImages().catch(err => {
  console.error('❌ 錯誤：', err);
  process.exit(1);
});
