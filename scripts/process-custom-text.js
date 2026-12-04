const fs = require('fs');

// 🌟 直接讀取根目錄的 custom_post.txt
let customText = "";
try {
  customText = fs.readFileSync('custom_post.txt', 'utf-8');
} catch (e) {
  console.log("找不到 custom_post.txt");
}

// 清理文字，確保換行符統一
customText = customText.replace(/\r\n/g, '\n');

// 用正則表達式精準捕捉 1. 2. 3. 4. 5. 開頭的段落
const regex = /(?:^|\n)\s*([1-5])[\.\)]\s*([\s\S]*?)(?=(?:\n\s*[1-5][\.\)])|$)/g;
let match;
const newsData = [];

while ((match = regex.exec(customText)) !== null) {
  let content = match[2].trim();
  // 將內容中的換行變成空格，保持排版靚仔
  content = content.replace(/\n/g, ' ');
  newsData.push({ point: content, detail: "" });
}

// 如果唔夠 5 條，就補底
while (newsData.length < 5) {
  newsData.push({ point: "（請提供更多內容）", detail: "" });
}

// 只取前 5 條
const finalData = newsData.slice(0, 5);

fs.writeFileSync('/tmp/custom_news.json', JSON.stringify(finalData));
console.log("✅ 已處理自訂文字並轉換為 JSON");
