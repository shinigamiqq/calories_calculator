import asyncio
import logging
import os
import requests

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage

BOT_TOKEN = os.getenv("BOT_TOKEN")
WEATHER_TOKEN = os.getenv("WEATHER_TOKEN")

logging.basicConfig(level=logging.INFO)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

users = {}


class ProfileStates(StatesGroup):
    weight = State()
    height = State()
    age = State()
    activity = State()
    city = State()


class FoodStates(StatesGroup):
    grams = State()


def get_weather(city: str):
    try:
        url = (
            f"https://api.openweathermap.org/data/2.5/weather"
            f"?q={city}&appid={WEATHER_TOKEN}&units=metric"
        )
        r = requests.get(url, timeout=5).json()
        return r["main"]["temp"]
    except Exception:
        return None


def calculate_water(user: dict):
    base = user["weight"] * 30
    activity_bonus = (user["activity"] // 30) * 500
    weather_bonus = 0

    temp = get_weather(user["city"])
    if temp and temp > 25:
        weather_bonus = 700

    return base + activity_bonus + weather_bonus


def calculate_calories(user: dict):
    base = 10 * user["weight"] + 6.25 * user["height"] - 5 * user["age"]
    activity_bonus = 300 if user["activity"] >= 30 else 200
    return int(base + activity_bonus)


def get_food_info(product_name):
    url = f"https://world.openfoodfacts.org/cgi/search.pl?action=process&search_terms={product_name}&json=true"
    response = requests.get(url)
    if response.status_code == 200:
        data = response.json()
        products = data.get('products', [])
        if products:
            first_product = products[0]
            return {
                'name': first_product.get('product_name', 'Неизвестно'),
                'calories': first_product.get('nutriments', {}).get('energy-kcal_100g', 0)
            }
        return None
    print(f"Ошибка: {response.status_code}")
    return None


@dp.message(Command("start"))
async def start(msg: Message):
    await msg.answer(
        "Привет! Я бот для расчёта воды, калорий и активности.\n\n"
        "/set_profile — настройка профиля\n"
        "/log_water <мл>\n"
        "/log_food <продукт>\n"
        "/log_workout <тип> <мин>\n"
        "/check_progress"
    )


@dp.message(Command("set_profile"))
async def set_profile(msg: Message, state: FSMContext):
    await msg.answer("Введите вес (кг):")
    await state.set_state(ProfileStates.weight)


@dp.message(ProfileStates.weight)
async def weight(msg: Message, state: FSMContext):
    await state.update_data(weight=int(msg.text))
    await msg.answer("Введите рост (см):")
    await state.set_state(ProfileStates.height)


@dp.message(ProfileStates.height)
async def height(msg: Message, state: FSMContext):
    await state.update_data(height=int(msg.text))
    await msg.answer("Введите возраст:")
    await state.set_state(ProfileStates.age)


@dp.message(ProfileStates.age)
async def age(msg: Message, state: FSMContext):
    await state.update_data(age=int(msg.text))
    await msg.answer("Минут активности в день:")
    await state.set_state(ProfileStates.activity)


@dp.message(ProfileStates.activity)
async def activity(msg: Message, state: FSMContext):
    await state.update_data(activity=int(msg.text))
    await msg.answer("В каком городе вы находитесь?")
    await state.set_state(ProfileStates.city)


@dp.message(ProfileStates.city)
async def city(msg: Message, state: FSMContext):
    data = await state.get_data()
    user_id = msg.from_user.id

    users[user_id] = {
        **data,
        "city": msg.text,
        "logged_water": 0,
        "logged_calories": 0,
        "burned_calories": 0,
    }

    users[user_id]["water_goal"] = calculate_water(users[user_id])
    users[user_id]["calorie_goal"] = calculate_calories(users[user_id])

    await msg.answer(
        f"Профиль сохранён!\n"
        f"Норма воды: {users[user_id]['water_goal']} мл\n"
        f"Норма калорий: {users[user_id]['calorie_goal']} ккал"
    )

    await state.clear()


@dp.message(Command("log_water"))
async def log_water(msg: Message):
    user = users.get(msg.from_user.id)
    if not user:
        return await msg.answer("Сначала настрой профиль (/set_profile)")

    amount = int(msg.text.split()[1])
    user["logged_water"] += amount

    await msg.answer(
        f"Записано {amount} мл\n"
        f"Осталось: {user['water_goal'] - user['logged_water']} мл"
    )


@dp.message(Command("log_food"))
async def log_food(msg: Message, state: FSMContext):
    product = msg.text.replace("/log_food", "").strip()
    info = get_food_info(product)

    if not info:
        return await msg.answer("Продукт не найден")

    await state.update_data(food=info)
    await msg.answer(
        f"{info['name']} — {info['calories']} ккал на 100 г\n"
        "Сколько грамм вы съели?"
    )
    await state.set_state(FoodStates.grams)


@dp.message(FoodStates.grams)
async def food_grams(msg: Message, state: FSMContext):
    data = await state.get_data()
    grams = int(msg.text)

    calories = data["food"]["calories"] * grams / 100
    users[msg.from_user.id]["logged_calories"] += calories

    await msg.answer(f"Записано: {int(calories)} ккал")
    await state.clear()


@dp.message(Command("log_workout"))
async def log_workout(msg: Message):
    user = users.get(msg.from_user.id)
    if not user:
        return await msg.answer("Сначала настрой профиль")

    _, workout, minutes = msg.text.split()
    minutes = int(minutes)

    burned = minutes * 10
    user["burned_calories"] += burned
    user["water_goal"] += (minutes // 30) * 200

    await msg.answer(
        f"{workout} {minutes} мин — {burned} ккал\n"
        "Не забудьте выпить воды!"
    )


@dp.message(Command("check_progress"))
async def check_progress(msg: Message):
    user = users.get(msg.from_user.id)
    if not user:
        return await msg.answer("Сначала настрой профиль")

    await msg.answer(
        f"Прогресс\n\n"
        f"Вода:\n"
        f"- {user['logged_water']} / {user['water_goal']} мл\n\n"
        f"Калории:\n"
        f"- Потреблено: {int(user['logged_calories'])}\n"
        f"- Сожжено: {user['burned_calories']}\n"
        f"- Баланс: {int(user['logged_calories'] - user['burned_calories'])}"
    )


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

