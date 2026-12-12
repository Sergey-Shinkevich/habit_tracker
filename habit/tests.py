from datetime import datetime, time, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.test import APITestCase

from habit.models import Habit
from habit.serializers import HabitSerializer
from habit.services import send_telegram_message
from habit.tasks import send_habit_reminders
from habit.validators import validate_habit_data

User = get_user_model()


class HabitValidationTests(APITestCase):
    """Тесты правил валидации привычек."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="user@example.com",
            password="StrongPassword123!",
        )
        self.pleasant_habit = Habit.objects.create(
            owner=self.user,
            place="Диван",
            time=time(20, 0),
            action="Посмотреть серию",
            is_pleasant=True,
            period=1,
            length=60,
        )
        self.useful_habit = Habit.objects.create(
            owner=self.user,
            place="Кухня",
            time=time(8, 0),
            action="Выпить стакан воды",
            is_pleasant=False,
            period=1,
            length=30,
        )

    def test_valid_useful_habit_with_reward(self):
        data = {
            "place": "Дом",
            "time": time(9, 0),
            "action": "Сделать зарядку",
            "is_pleasant": False,
            "linked": None,
            "reward": "Чашка кофе",
            "period": 1,
            "length": 120,
            "is_public": True,
        }
        validate_habit_data(data)

    def test_valid_useful_habit_with_pleasant_linked(self):
        data = {
            "place": "Дом",
            "time": time(19, 0),
            "action": "Почитать книгу",
            "is_pleasant": False,
            "linked": self.pleasant_habit,
            "reward": None,
            "period": 7,
            "length": 45,
        }
        validate_habit_data(data)

    def test_cannot_set_both_reward_and_linked(self):
        data = {
            "linked": self.pleasant_habit,
            "reward": "Шоколадка",
            "length": 30,
            "period": 1,
        }
        with self.assertRaises(DRFValidationError):
            validate_habit_data(data)

    def test_length_must_be_between_1_and_120_seconds(self):
        for bad_length in (0, 121):
            with self.subTest(length=bad_length):
                with self.assertRaises(DRFValidationError):
                    validate_habit_data({"length": bad_length, "period": 1})

    def test_linked_habit_must_be_pleasant(self):
        with self.assertRaises(DRFValidationError):
            validate_habit_data({"linked": self.useful_habit, "period": 1})

    def test_pleasant_habit_cannot_have_reward_or_linked(self):
        with self.assertRaises(DRFValidationError):
            validate_habit_data({"is_pleasant": True, "reward": "Отдых", "period": 1})

        with self.assertRaises(DRFValidationError):
            validate_habit_data({"is_pleasant": True, "linked": self.pleasant_habit, "period": 1})

    def test_period_must_be_between_1_and_7_days(self):
        for bad_period in (0, 8):
            with self.subTest(period=bad_period):
                with self.assertRaises(DRFValidationError):
                    validate_habit_data({"period": bad_period, "length": 30})

    def test_model_clean_runs_validation(self):
        habit = Habit(
            owner=self.user,
            place="Офис",
            time=time(10, 0),
            action="Разминка",
            is_pleasant=True,
            reward="Чай",
            period=1,
            length=20,
        )
        with self.assertRaises((DRFValidationError, DjangoValidationError)):
            habit.clean()

    def test_serializer_validates_data(self):
        serializer = HabitSerializer(
            data={
                "place": "Офис",
                "time": "10:00:00",
                "action": "Разминка",
                "is_pleasant": False,
                "linked": self.pleasant_habit.id,
                "reward": "Чай",
                "period": 1,
                "length": 20,
            }
        )
        self.assertFalse(serializer.is_valid())


class HabitAPITests(APITestCase):
    """Тесты CRUD, прав доступа, публичных привычек и пагинации."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="owner@example.com",
            password="StrongPassword123!",
        )
        self.other_user = User.objects.create_user(
            email="other@example.com",
            password="StrongPassword123!",
        )
        self.client.force_authenticate(user=self.user)

        self.my_private_habit = Habit.objects.create(
            owner=self.user,
            place="Дом",
            time=time(7, 30),
            action="Медитация",
            is_pleasant=False,
            period=1,
            length=60,
            is_public=False,
        )
        self.other_public_habit = Habit.objects.create(
            owner=self.other_user,
            place="Парк",
            time=time(18, 0),
            action="Пробежка",
            is_pleasant=False,
            period=2,
            length=90,
            is_public=True,
        )
        self.other_private_habit = Habit.objects.create(
            owner=self.other_user,
            place="Комната",
            time=time(22, 0),
            action="Дневник",
            is_pleasant=True,
            period=1,
            length=40,
            is_public=False,
        )

    def test_unauthenticated_user_gets_401(self):
        self.client.force_authenticate(user=None)
        url = reverse("habit:habit-list")
        response = self.client.get(url)
        self.assertIn(response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    def test_list_returns_only_current_user_habits(self):
        url = reverse("habit:habit-list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        results = response.data["results"] if "results" in response.data else response.data
        ids = [item["id"] for item in results]
        self.assertIn(self.my_private_habit.id, ids)
        self.assertNotIn(self.other_public_habit.id, ids)
        self.assertNotIn(self.other_private_habit.id, ids)

    def test_public_list_returns_only_public_habits(self):
        url = reverse("habit:habit-public-list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        results = response.data["results"] if "results" in response.data else response.data
        ids = [item["id"] for item in results]
        self.assertIn(self.other_public_habit.id, ids)
        self.assertNotIn(self.my_private_habit.id, ids)
        self.assertNotIn(self.other_private_habit.id, ids)

    def test_create_habit_sets_owner_automatically(self):
        url = reverse("habit:habit-create")
        payload = {
            "place": "Кухня",
            "time": "08:15:00",
            "action": "Выпить воду",
            "is_pleasant": False,
            "period": 1,
            "length": 15,
            "is_public": True,
        }
        response = self.client.post(url, payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        created = Habit.objects.get(id=response.data["id"])
        self.assertEqual(created.owner, self.user)

    def test_owner_can_retrieve_update_and_delete_own_habit(self):
        detail_url = reverse("habit:habit-retrieve", kwargs={"pk": self.my_private_habit.pk})
        update_url = reverse("habit:habit-update", kwargs={"pk": self.my_private_habit.pk})
        delete_url = reverse("habit:habit-delete", kwargs={"pk": self.my_private_habit.pk})

        self.assertEqual(self.client.get(detail_url).status_code, status.HTTP_200_OK)

        patch_resp = self.client.patch(update_url, {"action": "Утренняя медитация"}, format="json")
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        self.my_private_habit.refresh_from_db()
        self.assertEqual(self.my_private_habit.action, "Утренняя медитация")

        del_resp = self.client.delete(delete_url)
        self.assertEqual(del_resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Habit.objects.filter(pk=self.my_private_habit.pk).exists())

    def test_cannot_update_or_delete_other_users_habit(self):
        update_url = reverse("habit:habit-update", kwargs={"pk": self.other_public_habit.pk})
        delete_url = reverse("habit:habit-delete", kwargs={"pk": self.other_public_habit.pk})

        self.assertEqual(
            self.client.patch(update_url, {"action": "Взлом"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.delete(delete_url).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_pagination_on_habit_list(self):
        for i in range(6):
            Habit.objects.create(
                owner=self.user,
                place="Дом",
                time=time(10, i),
                action=f"Привычка {i}",
                is_pleasant=False,
                period=1,
                length=30,
            )

        url = reverse("habit:habit-list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("results", response.data)
        self.assertEqual(len(response.data["results"]), 5)
        self.assertIsNotNone(response.data["next"])


class TelegramServiceTests(APITestCase):
    """Тесты функции отправки сообщений в Telegram."""

    @override_settings(TG_BOT_TOKEN="123456:ABC-DEF")
    @patch("habit.services.requests.post")
    def test_send_telegram_message_posts_to_bot_api(self, mock_post):
        send_telegram_message(777888999, "Тестовое напоминание")

        mock_post.assert_called_once_with(
            "https://api.telegram.org/bot123456:ABC-DEF/sendMessage",
            json={"chat_id": 777888999, "text": "Тестовое напоминание"},
            timeout=10,
        )

    @override_settings(TG_BOT_TOKEN="")
    @patch("habit.services.requests.post")
    def test_send_telegram_message_skips_without_token(self, mock_post):
        send_telegram_message(777888999, "Тестовое напоминание")
        mock_post.assert_not_called()

    @override_settings(TG_BOT_TOKEN="123456:ABC-DEF")
    @patch("habit.services.requests.post")
    def test_send_telegram_message_skips_without_chat_id(self, mock_post):
        send_telegram_message(None, "Тестовое напоминание")
        mock_post.assert_not_called()


class HabitReminderTaskTests(APITestCase):
    """Тесты периодической задачи send_habit_reminders."""

    def setUp(self):
        self.tz = ZoneInfo("Europe/Moscow")
        self.fixed_now = datetime(2026, 11, 26, 8, 30, 0, tzinfo=self.tz)
        self.today = self.fixed_now.date()

        self.user_with_tg = User.objects.create_user(
            email="tguser@example.com",
            password="StrongPassword123!",
            tg_chat_id=555111222,
        )
        self.user_without_tg = User.objects.create_user(
            email="notg@example.com",
            password="StrongPassword123!",
            tg_chat_id=None,
        )
        self.pleasant_habit = Habit.objects.create(
            owner=self.user_with_tg,
            place="Диван",
            time=time(21, 0),
            action="Послушать музыку",
            is_pleasant=True,
            period=1,
            length=60,
        )

    @patch("habit.tasks.send_telegram_message")
    @patch("habit.tasks.timezone.localtime")
    def test_sends_reminder_and_updates_last_sent_when_time_matches(self, mock_localtime, mock_send):
        mock_localtime.return_value = self.fixed_now

        habit_with_reward = Habit.objects.create(
            owner=self.user_with_tg,
            place="Кухня",
            time=time(8, 30),
            action="Выпить стакан воды",
            reward="Кофе",
            period=1,
            length=20,
        )
        habit_with_linked = Habit.objects.create(
            owner=self.user_with_tg,
            place="Комната",
            time=time(8, 30),
            action="Сделать зарядку",
            linked=self.pleasant_habit,
            period=2,
            length=90,
        )
        # Привычка с другим временем — должна быть проигнорирована
        Habit.objects.create(
            owner=self.user_with_tg,
            place="Офис",
            time=time(9, 0),
            action="Проверить задачи",
            period=1,
            length=30,
        )
        # Пользователь без tg_chat_id — должен быть проигнорирован
        Habit.objects.create(
            owner=self.user_without_tg,
            place="Дом",
            time=time(8, 30),
            action="Почитать",
            period=1,
            length=45,
        )

        send_habit_reminders()

        self.assertEqual(mock_send.call_count, 2)
        sent_calls = {call.args[0]: call.args[1] for call in mock_send.call_args_list}
        self.assertIn(555111222, sent_calls)

        all_messages = "\n".join(call.args[1] for call in mock_send.call_args_list)
        self.assertIn("Выпить стакан воды", all_messages)
        self.assertIn("Вознаграждение: Кофе", all_messages)
        self.assertIn("Сделать зарядку", all_messages)
        self.assertIn("Приятная привычка после: Послушать музыку", all_messages)

        habit_with_reward.refresh_from_db()
        habit_with_linked.refresh_from_db()
        self.assertEqual(habit_with_reward.last_sent, self.today)
        self.assertEqual(habit_with_linked.last_sent, self.today)

    @patch("habit.tasks.send_telegram_message")
    @patch("habit.tasks.timezone.localtime")
    def test_skips_habit_when_period_has_not_elapsed(self, mock_localtime, mock_send):
        mock_localtime.return_value = self.fixed_now

        # Период 3 дня, отправляли 1 день назад -> пропускаем
        habit_too_early = Habit.objects.create(
            owner=self.user_with_tg,
            place="Балкон",
            time=time(8, 30),
            action="Полить цветы",
            period=3,
            length=40,
            last_sent=self.today - timedelta(days=1),
        )
        # Период 2 дня, отправляли 2 дня назад -> days_passed == 2 >= period -> отправляем
        habit_due = Habit.objects.create(
            owner=self.user_with_tg,
            place="Стол",
            time=time(8, 30),
            action="Разобрать почту",
            period=2,
            length=50,
            last_sent=self.today - timedelta(days=2),
        )

        send_habit_reminders()

        mock_send.assert_called_once()
        self.assertIn("Разобрать почту", mock_send.call_args.args[1])

        habit_too_early.refresh_from_db()
        habit_due.refresh_from_db()
        self.assertEqual(habit_too_early.last_sent, self.today - timedelta(days=1))
        self.assertEqual(habit_due.last_sent, self.today)
