import os
import re
import json
import requests
import time
from datetime import datetime

# --- الإعدادات الأساسية ---
FB_PAGE_ID = os.getenv('FB_PAGE_ID')
FB_PAGE_TOKEN = os.getenv('FB_TOKEN')
DB_FILE = "last_news_id.txt"
SOURCE_CHANNEL = 'CastleInfoiq'

def clean_news_text(text):
    if not text: return ""
    text = re.sub(r'اشتـــرك\s*الآن\s*:\-?\s*https://t\.me/CastleInfoiq', '', text)
    return text.strip()

def print_fb_error(r):
    # ---------- طباعة وتحديد نوع الخطأ ----------
    try:
        error_data = r.json()
        error_msg = error_data.get('error', {}).get('message', r.text)
        error_code = error_data.get('error', {}).get('code', -1)

        # كود 190 في فيسبوك يعني أن هناك مشكلة في التوكن
        if error_code == 190:
            print(f"❌ خطأ في التوكن (Token Error): التوكن منتهي الصلاحية أو غير صالح. يرجى توليد توكن جديد وتحديثه في إعدادات جيتهاب. تفاصيل الخطأ: {error_msg}")
        else:
            print(f"❌ خطأ من فيسبوك: {error_msg} (كود الخطأ: {error_code})")
    except Exception:
        print(f"❌ خطأ غير معروف من فيسبوك: {r.text}")
    # -----------------------------------------------------------

def post_to_facebook(message, image_urls=None):
    if not image_urls:
        image_urls = []
    elif isinstance(image_urls, str):
        image_urls = [image_urls]

    temp_files = []
    try:
        # تحميل كل الصور المؤقتة أولاً مع التحقق من نجاح التحميل
        for idx, img_url in enumerate(image_urls, start=1):
            img_res = requests.get(img_url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
            if img_res.status_code != 200 or not img_res.content:
                print(f"⚠️ فشل تحميل الصورة رقم {idx} من {img_url} — status: {img_res.status_code}")
                return False
            temp_path = f'temp_img_{idx}.jpg'
            with open(temp_path, 'wb') as handler:
                handler.write(img_res.content)
            temp_files.append(temp_path)

        if len(temp_files) == 1:
            # صورة واحدة — نفس الطريقة الحالية
            url = f"https://graph.facebook.com/v19.0/{FB_PAGE_ID}/photos"
            with open(temp_files[0], 'rb') as img_file:
                files = {'source': img_file}
                payload = {'caption': message, 'access_token': FB_PAGE_TOKEN}
                r = requests.post(url, data=payload, files=files, timeout=25)
        elif len(temp_files) > 1:
            # ألبوم صور — رفع كل صورة كغير منشورة ثم جمعها بمنشور واحد مع النص
            print(f"🖼️ جاري رفع ألبوم يحتوي على {len(temp_files)} صور...")
            media_ids = []
            upload_url = f"https://graph.facebook.com/v19.0/{FB_PAGE_ID}/photos"
            for idx, temp_path in enumerate(temp_files, start=1):
                with open(temp_path, 'rb') as img_file:
                    files = {'source': img_file}
                    payload = {'published': 'false', 'access_token': FB_PAGE_TOKEN}
                    up_res = requests.post(upload_url, data=payload, files=files, timeout=25)

                if up_res.status_code != 200:
                    print(f"❌ فشل رفع الصورة رقم {idx} من الألبوم:")
                    print_fb_error(up_res)
                    return False

                media_id = up_res.json().get('id')
                if not media_id:
                    print(f"❌ ما رجع media_id للصورة رقم {idx} من الألبوم: {up_res.text}")
                    return False
                media_ids.append(media_id)

            url = f"https://graph.facebook.com/v19.0/{FB_PAGE_ID}/feed"
            payload = {'message': message, 'access_token': FB_PAGE_TOKEN}
            for idx, media_id in enumerate(media_ids):
                payload[f'attached_media[{idx}]'] = json.dumps({'media_fbid': str(media_id)})
            r = requests.post(url, data=payload, timeout=25)
        else:
            # منشور نصي فقط
            url = f"https://graph.facebook.com/v19.0/{FB_PAGE_ID}/feed"
            payload = {'message': message, 'access_token': FB_PAGE_TOKEN}
            r = requests.post(url, data=payload, timeout=15)

        if r.status_code != 200:
            print_fb_error(r)

        return r.status_code == 200
    except Exception as e:
        print(f"⚠️ خطأ في الاستعلام: {e}")
        return False
    finally:
        for temp_path in temp_files:
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except Exception as cleanup_err:
                    print(f"⚠️ تعذر حذف الصورة المؤقتة ({temp_path}): {cleanup_err}")

def main():
    if not os.path.exists(DB_FILE): open(DB_FILE, 'w').close()
    with open(DB_FILE, 'r', encoding='utf-8') as f: history = f.read().splitlines()

    headers = {'User-Agent': 'Mozilla/5.0'}
    res = requests.get(f"https://t.me/s/{SOURCE_CHANNEL}", headers=headers, timeout=15)
    if res.status_code != 200:
        print(f"🚨 فشل فتح صفحة القناة @{SOURCE_CHANNEL} — status: {res.status_code}")
        return

    # تقسيم الصفحة حسب بداية كل منشور حتى ما تنقصّ الألبومات أو النصوص
    blocks = re.split(r'<div class="tgme_widget_message_wrap\b', res.text)[1:]
    items = []
    for block in blocks:
        post_match = re.search(r'data-post="[^"\/]+/(\d+)"', block)
        if post_match:
            items.append((post_match.group(1), block))

    print(f"📡 تم العثور على {len(items)} منشور من @{SOURCE_CHANNEL} (قبل فلترة التكرار)")
    if not items:
        print("🚨 ما تم العثور على أي منشورات من صفحة تلكرام — تحقق من بنية الصفحة.")
        return

    for msg_id, item in reversed(items[-5:]):
        if msg_id.strip() in history: continue

        # استخراج النص
        msg_match = re.search(r'class="tgme_widget_message_text[^>]*>(.*?)</div>', item, re.DOTALL)
        raw_text = re.sub(r'<[^>]+>', '', msg_match.group(1).replace('<br/>', '\n').replace('<br>', '\n')).strip() if msg_match else ""
        clean_text = clean_news_text(raw_text)

        # استخراج كل صور المنشور (مفردة أو ألبوم) مع استبعاد الإيموجي ومنع تكرار https:
        photo_tags = re.findall(r'<(?:a|div)[^>]*class="[^"]*tgme_widget_message_photo_wrap[^"]*"[^>]*>', item)
        image_urls = []
        for tag in photo_tags:
            url_match = re.search(r"background-image\s*:\s*url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", tag)
            if not url_match:
                continue
            raw_img_url = url_match.group(1).strip()
            if 'telegram.org/img/emoji/' in raw_img_url:
                continue
            if raw_img_url.startswith('//'):
                img_url = 'https:' + raw_img_url
            elif raw_img_url.startswith(('http://', 'https://')):
                img_url = raw_img_url
            else:
                continue
            if img_url not in image_urls:
                image_urls.append(img_url)

        # منع نشر صورة أو ألبوم بدون نص
        if not clean_text:
            print(f"⚠️ تم تخطي المنشور {msg_id} لأن النص فارغ (عدد الصور: {len(image_urls)})")
            continue

        print(f"🔄 معالجة المنشور {msg_id} — عدد الصور: {len(image_urls)}")
        if post_to_facebook(clean_text, image_urls):
            print(f"✅ تم نشر المنشور {msg_id}")
            with open(DB_FILE, 'a', encoding='utf-8') as f: f.write(msg_id + "\n")
            time.sleep(5)
        else:
            print(f"⏭️ فشل نشر المنشور {msg_id} — سيبقى خارج السجل لإعادة المحاولة بالتشغيلة القادمة.")

if __name__ == "__main__":
    main()
