# Как добавить фото залов

## Шаг 1 — Получи file_id фото
1. Запусти бота локально
2. Отправь боту каждое фото залов
3. Добавь в bot временный хендлер чтобы бот показал file_id:

   async def get_file_id(update, context):
       photo = update.message.photo[-1]
       await update.message.reply_text(photo.file_id)
   app.add_handler(MessageHandler(filters.PHOTO, get_file_id))

4. Скопируй file_id каждого фото

## Шаг 2 — Добавь в Render Environment
PHOTO_PREMIUM  = AgACAgIAAxk... (file_id Premium Hall)
PHOTO_BENEFISS = AgACAgIAAxk... (file_id Benefiss Hall)
PHOTO_VIP      = AgACAgIAAxk... (file_id VIP King Room)

## Шаг 3 — Manual Deploy на Render
Готово! Бот будет показывать фото залов.
