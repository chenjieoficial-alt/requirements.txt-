import asyncio
import json
import os
import re
from pathlib import Path

import aiohttp
import discord
from aiohttp import web
from discord.ext import commands
from discord.ui import Button, Modal, Select, TextInput, View

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
SHOP_CHANNEL_ID = int(os.getenv("SHOP_CHANNEL_ID", "1386133958651285628"))
STAFF_LOG_CHANNEL_ID = int(os.getenv("STAFF_LOG_CHANNEL_ID", "0"))
ROBLOX_COOKIE = os.getenv("ROBLOX_COOKIE", "").strip()
GITHUB_RAW_BASE = os.getenv(
    "GITHUB_RAW_BASE",
    "https://raw.githubusercontent.com/chenjieoficial/requirements.txt/main/deliverables",
).rstrip("/")
PORT = int(os.getenv("PORT", "10000"))

STATE_FILE = Path("pending_orders.json")

PRODUCTS = {
    "sword_fight": {
        "name": "Sword Fight",
        "rbx": 500,
        "usd": "5.00",
        "gamepass_id": 111111111,  # Pon tu ID real de Gamepass
        "file": "sword_fight.rbxl",
    },
    "v4": {
        "name": "V4",
        "rbx": 500,
        "usd": "5.00",
        "gamepass_id": 222222222,
        "file": "v4.rbxl",
    },
    "tahu_morphs": {
        "name": "Tahu with morphs",
        "rbx": 2000,
        "usd": "20.00",
        "gamepass_id": 333333333,
        "file": "tahu_morphs.rbxl",
    },
    "fun_combat": {
        "name": "Fun Combat",
        "rbx": 200,
        "usd": "2.00",
        "gamepass_id": 444444444,
        "file": "fun_combat.rbxl",
    },
    "slap": {
        "name": "Slap",
        "rbx": 200,
        "usd": "2.00",
        "gamepass_id": 555555555,
        "file": "slap.rbxl",
    },
}


def load_state() -> dict:
    if not STATE_FILE.exists():
        return {"robux_pending": {}, "giftcards": {}}
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"robux_pending": {}, "giftcards": {}}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


state = load_state()


async def get_roblox_user_id(session: aiohttp.ClientSession, username: str) -> int | None:
    url = "https://users.roblox.com/v1/usernames/users"
    payload = {"usernames": [username], "excludeBannedUsers": True}
    async with session.post(url, json=payload, timeout=15) as resp:
        if resp.status != 200:
            return None
        data = await resp.json()
        results = data.get("data", [])
        if not results:
            return None
        return int(results[0]["id"])


async def check_gamepass_ownership(user_id: int, gamepass_id: int) -> bool:
    url = f"https://inventory.roblox.com/v1/users/{user_id}/items/GamePass/{gamepass_id}"
    headers = {}
    if ROBLOX_COOKIE:
        headers["Cookie"] = f".ROBLOSECURITY={ROBLOX_COOKIE}"
    async with aiohttp.ClientSession(headers=headers) as session:
        async with session.get(url, timeout=15) as resp:
            if resp.status != 200:
                return False
            data = await resp.json()
            return len(data.get("data", [])) > 0


def is_valid_code_format(code: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9\-]{8,32}", code.strip()))


class StaffApprovalView(View):
    def __init__(self, order_id: str):
        super().__init__(timeout=None)
        self.order_id = order_id

    @discord.ui.button(
        label="Aprobar y entregar",
        style=discord.ButtonStyle.success,
        custom_id="approve_giftcard",
    )
    async def approve(self, interaction: discord.Interaction, button: Button):
        order = state["giftcards"].get(self.order_id)
        if not order:
            await interaction.response.send_message("Orden no encontrada o ya procesada.", ephemeral=True)
            return

        product = PRODUCTS[order["product_key"]]
        download_url = f"{GITHUB_RAW_BASE}/{product['file']}"
        try:
            buyer = await interaction.client.fetch_user(int(order["buyer_id"]))
            await buyer.send(
                f"✅ Tu tarjeta de regalo para **{product['name']}** fue verificada.\n"
                f"Aquí tienes tu archivo:\n{download_url}"
            )
            order["status"] = "approved"
            save_state(state)
            await interaction.response.edit_message(
                content=f"✅ Aprobado por {interaction.user.mention}. Entregado a <@{order['buyer_id']}>.",
                view=None,
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "No pude enviar el DM al comprador (tiene los DMs cerrados).", ephemeral=True
            )

    @discord.ui.button(
        label="Rechazar",
        style=discord.ButtonStyle.danger,
        custom_id="reject_giftcard",
    )
    async def reject(self, interaction: discord.Interaction, button: Button):
        order = state["giftcards"].get(self.order_id)
        if not order:
            await interaction.response.send_message("Orden no encontrada o ya procesada.", ephemeral=True)
            return

        try:
            buyer = await interaction.client.fetch_user(int(order["buyer_id"]))
            await buyer.send(
                f"❌ Tu código `{order['code']}` no pudo ser verificado como válido. Revisa e inténtalo de nuevo."
            )
        except discord.Forbidden:
            pass

        order["status"] = "rejected"
        save_state(state)
        await interaction.response.edit_message(
            content=f"❌ Rechazado por {interaction.user.mention}.", view=None
        )


class GiftCardModal(Modal, title="Tarjeta de Regalo PayPal"):
    code = TextInput(
        label="Código de la tarjeta de regalo",
        placeholder="XXXX-XXXX-XXXX-XXXX",
        min_length=8,
        max_length=32,
        required=True,
    )

    def __init__(self, product_key: str):
        super().__init__()
        self.product_key = product_key

    async def on_submit(self, interaction: discord.Interaction):
        raw_code = self.code.value.strip()
        if not is_valid_code_format(raw_code):
            await interaction.response.send_message(
                "El formato del código no parece válido.", ephemeral=True
            )
            return

        product = PRODUCTS[self.product_key]
        order_id = f"{interaction.user.id}_{interaction.id}"
        state["giftcards"][order_id] = {
            "buyer_id": str(interaction.user.id),
            "product_key": self.product_key,
            "code": raw_code,
            "status": "pending",
        }
        save_state(state)

        staff_channel = interaction.client.get_channel(STAFF_LOG_CHANNEL_ID)
        if staff_channel:
            embed = discord.Embed(
                title="Tarjeta de regalo por verificar",
                description=(
                    f"**Comprador:** {interaction.user.mention} (`{interaction.user.id}`)\n"
                    f"**Producto:** {product['name']} (${product['usd']} USD)\n"
                    f"**Código:** `{raw_code}`"
                ),
                color=discord.Color.orange(),
            )
            await staff_channel.send(embed=embed, view=StaffApprovalView(order_id))

        await interaction.response.send_message(
            "⏳ Código enviado para verificación. Cuando sea aprobado recibirás el archivo aquí.",
            ephemeral=True,
        )


class CashCheckoutView(View):
    def __init__(self, product_key: str):
        super().__init__(timeout=300)
        self.product_key = product_key

    @discord.ui.button(label="Ingresar código de tarjeta", style=discord.ButtonStyle.success)
    async def enter_code(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(GiftCardModal(self.product_key))


class StudioFileSelect(Select):
    def __init__(self, payment_method: str):
        self.payment_method = payment_method
        options = []
        for key, data in PRODUCTS.items():
            price_text = f"{data['rbx']} RBX" if payment_method == "robux" else f"${data['usd']} USD"
            options.append(
                discord.SelectOption(label=data["name"], description=price_text, value=key)
            )
        super().__init__(placeholder="Elige el Studio File que quieres comprar...", options=options)

    async def callback(self, interaction: discord.Interaction):
        product_key = self.values[0]
        product = PRODUCTS[product_key]

        if self.payment_method == "robux":
            gamepass_url = f"https://www.roblox.com/game-pass/{product['gamepass_id']}"
            state["robux_pending"][str(interaction.user.id)] = product_key
            save_state(state)

            embed = discord.Embed(
                title=f"Comprar {product['name']} (Robux)",
                description=(
                    f"**Precio:** {product['rbx']} RBX\n"
                    f"**Gamepass:** [Comprar aquí]({gamepass_url})\n\n"
                    "1. Compra el Gamepass.\n"
                    "2. Escribe aquí tu **usuario de Roblox** (mayúsculas o minúsculas).\n"
                    "3. El bot verificará la compra y te mandará el archivo."
                ),
                color=discord.Color.blue(),
            )
            await interaction.response.send_message(embed=embed)
        else:
            embed = discord.Embed(
                title=f"Comprar {product['name']} (Cash / Tarjeta PayPal)",
                description=(
                    f"**Precio:** ${product['usd']} USD\n\n"
                    "Pulsa **Ingresar código de tarjeta** para enviar tu tarjeta de regalo de PayPal."
                ),
                color=discord.Color.green(),
            )
            await interaction.response.send_message(embed=embed, view=CashCheckoutView(product_key))


class PaymentSelect(Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="Robux", description="Pagar con Gamepass", value="robux"),
            discord.SelectOption(label="Cash", description="Tarjeta de regalo PayPal", value="cash"),
        ]
        super().__init__(
            placeholder="Elige tu método de pago...",
            options=options,
            custom_id="payment_select_menu",
        )

    async def callback(self, interaction: discord.Interaction):
        payment_method = self.values[0]
        label = "Robux" if payment_method == "robux" else "Cash (Tarjeta de regalo PayPal)"
        await interaction.response.send_message(
            f"Te envié un DM con **Studio Files** ({label}).", ephemeral=True
        )
        try:
            view = View(timeout=300)
            view.add_item(StudioFileSelect(payment_method))
            await interaction.user.send(
                f"Método: **{label}** — Elige el **Studio File**:", view=view
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "Activa los DMs de servidores en tu privacidad para poder recibir el menú.",
                ephemeral=True,
            )


class PaymentView(View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(PaymentSelect())


class ShopBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)
        self.shop_posted = False

    async def setup_hook(self):
        self.add_view(PaymentView())
        for order_id, order in state["giftcards"].items():
            if order.get("status") == "pending":
                self.add_view(StaffApprovalView(order_id))

    async def on_ready(self):
        if not self.shop_posted:
            channel = self.get_channel(SHOP_CHANNEL_ID)
            if channel:
                embed = discord.Embed(
                    title="Tienda — Studio Files",
                    description="Selecciona **Robux** o **Cash** para recibir el menú de archivos por DM.",
                    color=discord.Color.dark_purple(),
                )
                await channel.send(embed=embed, view=PaymentView())
                self.shop_posted = True
        print(f"Conectado como {self.user}")

    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return

        uid = str(message.author.id)
        if isinstance(message.channel, discord.DMChannel) and uid in state["robux_pending"]:
            product_key = state["robux_pending"][uid]
            product = PRODUCTS[product_key]
            username = message.content.strip()

            await message.channel.send(f"Verificando `{username}` en Roblox...")
            async with aiohttp.ClientSession() as session:
                user_id = await get_roblox_user_id(session, username)

            if not user_id:
                await message.channel.send("No encontré ese usuario de Roblox. Inténtalo de nuevo.")
                return

            has_pass = await check_gamepass_ownership(user_id, product["gamepass_id"])
            if has_pass:
                state["robux_pending"].pop(uid, None)
                save_state(state)
                download_url = f"{GITHUB_RAW_BASE}/{product['file']}"
                await message.channel.send(
                    f"✅ Gamepass confirmado para **{username}**.\n"
                    f"Aquí tienes **{product['name']}**:\n{download_url}"
                )
            else:
                await message.channel.send(
                    f"❌ **{username}** aún no tiene el Gamepass de **{product['name']}**. Cómpralo y vuelve a escribir tu usuario."
                )
            return

        await self.process_commands(message)


async def start_health_server():
    app = web.Application()
    app.router.add_get("/health", lambda req: web.Response(text="OK"))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()


async def main():
    if not TOKEN:
        raise RuntimeError("Falta la variable de entorno DISCORD_TOKEN")
    await start_health_server()
    bot = ShopBot()
    async with bot:
        await bot.start(TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
