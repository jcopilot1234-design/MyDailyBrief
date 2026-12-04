const fs = require('fs');

const customText = process.env.CUSTOM_TEXT || '';
// 用「1. 2. 3. 4. 5.」或換行將文字分割
const points = customText.split(/\n(?=[1-5][\.\)])/).filter(t => t.trim() !== '');

const newsData = [];
for (let i = 0; i < 5; i++) {
  if (points[i]) {
    // 移除開頭嘅數字同符號
    let text = points[i].replace(/^[1-5][\.\)]\s*/, '').trim();
    newsData.push({ point: text, detail: "" }); // detail 留空，因為你已經寫得好詳細
  } else {
    newsData.push({ point: "（請提供更多內容）", detail: "" });
  }
}

fs.writeFileSync('/tmp/custom_news.json', JSON.stringify(newsData));
console.log("✅ 已處理自訂文字並轉換為 JSON");
