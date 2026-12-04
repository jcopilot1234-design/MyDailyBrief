const puppeteer = require('puppeteer');
const fs = require('fs');
const path = require('path');

async function generateImages() {
  const newsData = JSON.parse(process.env.NEWS_DATA || '[]');
  const label = process.env.IG_LABEL || 'MARKET UPDATE';
  const emoji = process.env.IG_EMOJI || '📊';
  
  // 強制使用香港時區並格式化為 YYYY-MM-DD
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
  await page.setViewport({ width: 1080, height: 1350 });
  
  // 強制用正則表達式全局替換 (加咗 /g)
  let html = template
    .replace(/\{\{LABEL\}\}/g, label)
    .replace(/\{\{EMOJI\}\}/g, emoji)
    .replace(/\{\{DATE\}\}/g, date); 
  
  for (let i = 1; i <= 5; i++) {
    const item = newsData[i - 1] || {};
    html = html.replace(new RegExp(`\\{\\{POINT_${i}\\}\\}`, 'g'), item.point || '暫無數據');
  }
  
  try {
    await page.setContent(html, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await new Promise(resolve => setTimeout(resolve, 500));
    
    await page.screenshot({ path: path.join(outputDir, 'summary.png'), type: 'png' });
    console.log(`✅ 生成 summary.png 成功 (日期: ${date}, Emoji: ${emoji})`);
  } catch (err) {
    console.error('❌ 生成失敗：', err.message);
  }
  
  await browser.close();
}

generateImages().catch(err => {
  console.error('❌ 錯誤：', err);
  process.exit(1);
});
