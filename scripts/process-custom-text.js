const fs = require('fs');

let customText = "";
try {
  customText = fs.readFileSync('custom_post.txt', 'utf-8');
} catch (e) {
  console.log("找不到 custom_post.txt");
}

// 清理多餘空格
customText = customText.replace(/\r\n/g, '\n').replace(/\n{3,}/g, '\n\n');

// 用正則表達式精準捕捉 1. 到 5. 的內容
const regex = /(?:^|\n)\s*([1-5])[\.\)]\s*【([\s\S]*?)】\s*([\s\S]*?)(?=(?:\n\s*[1-5][\.\)])|$)/g;
let match;
const newsData = [];

while ((match = regex.exec(customText)) !== null) {
  let title = match[2].trim();
  let content = match[3].trim();
  
  // 強制刪除「🔗 新聞來源」及其後的網址
  content = content.replace(/🔗.*$/gm, '').trim();
  content = content.replace(/https?:\/\/[^\s]+/g, '').trim();
  
  // 嚴格限制兩句（如果太長就截斷）
  let sentences = content.match(/[^。！？]+[。！？]?/g) || [];
  if (sentences.length > 2) {
    content = sentences.slice(0, 2).join('');
  }
  
  newsData.push({ point: title, detail: content });
}

while (newsData.length < 5) {
  newsData.push({ point: "（請提供更多內容）", detail: "" });
}

fs.writeFileSync('/tmp/custom_news.json', JSON.stringify(newsData.slice(0, 5)));
console.log("✅ 已處理自訂文字並清理網址");
