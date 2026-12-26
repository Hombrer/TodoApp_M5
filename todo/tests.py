"""Тесты модуля 4: формы, представления, PRG."""

import datetime as dt

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .forms import ProjectForm, TaskForm
from .models import Project, Task

User = get_user_model()


class ProjectFormTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("tester", password="secret12345")

    def test_slug_is_generated_from_title(self):
        form = ProjectForm(
            data={"title": "Новый проект", "status": Project.Status.PLANNED, "slug": "", "description": ""}
        )
        self.assertTrue(form.is_valid(), form.errors)
        project = form.save(commit=False)
        project.owner = self.user
        project.save()
        self.assertEqual(project.slug, "novyy-proekt")

    def test_past_deadline_is_rejected_for_new_project(self):
        yesterday = timezone.localdate() - dt.timedelta(days=1)
        form = ProjectForm(data={"title": "Старый", "status": Project.Status.PLANNED, "deadline": yesterday})
        self.assertFalse(form.is_valid())
        self.assertIn("deadline", form.errors)

    def test_active_project_requires_deadline(self):
        form = ProjectForm(data={"title": "Без даты", "status": Project.Status.ACTIVE, "deadline": ""})
        self.assertFalse(form.is_valid())
        self.assertIn("дедлайн", str(form.non_field_errors()).lower())

    def test_valid_project_is_saved(self):
        form = ProjectForm(
            data={
                "title": "Портал",
                "slug": "portal",
                "status": Project.Status.PLANNED,
                "deadline": timezone.localdate() + dt.timedelta(days=10),
                "description": "Описание",
            }
        )
        self.assertTrue(form.is_valid(), form.errors)
        project = form.save(commit=False)
        project.owner = self.user
        project.save()
        self.assertEqual(Project.objects.count(), 1)


class TaskFormTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("dev", password="secret12345")
        self.project = Project.objects.create(
            title="Проект", slug="project", owner=self.user,
            deadline=timezone.localdate() + dt.timedelta(days=20),
        )

    def task_data(self, **overrides):
        data = {
            "project": self.project.pk,
            "title": "Задача",
            "status": Task.Status.TODO,
            "priority": Task.Priority.NORMAL,
            "assignee": self.user.pk,
            "estimated_hours": "2.0",
            "due_date": "",
            "description": "",
        }
        data.update(overrides)
        return data

    def test_duplicate_title_in_project_is_rejected(self):
        Task.objects.create(project=self.project, title="Задача")
        form = TaskForm(data=self.task_data())
        self.assertFalse(form.is_valid())
        self.assertIn("title", form.errors)

    def test_due_date_after_project_deadline_is_rejected(self):
        form = TaskForm(data=self.task_data(due_date=self.project.deadline + dt.timedelta(days=1)))
        self.assertFalse(form.is_valid())
        self.assertIn("due_date", form.errors)

    def test_done_task_requires_assignee(self):
        form = TaskForm(data=self.task_data(status=Task.Status.DONE, assignee=""))
        self.assertFalse(form.is_valid())
        self.assertIn("assignee", form.errors)

    def test_valid_task_is_saved(self):
        form = TaskForm(data=self.task_data())
        self.assertTrue(form.is_valid(), form.errors)
        task = form.save()
        self.assertEqual(task.project, self.project)


class ProjectViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("user", password="secret12345")
        self.project = Project.objects.create(title="Проект", slug="project", owner=self.user)

    def test_list_page_is_available(self):
        response = self.client.get(reverse("todo:project_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Проект")

    def test_detail_page_shows_tasks(self):
        Task.objects.create(project=self.project, title="Проверить форму")
        response = self.client.get(self.project.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Проверить форму")

    def test_create_redirects_and_saves(self):
        response = self.client.post(
            reverse("todo:project_create"),
            {"title": "Новый", "slug": "", "status": Project.Status.PLANNED, "description": ""},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Project.objects.filter(title="Новый").exists())

    def test_invalid_create_renders_form_with_error(self):
        response = self.client.post(
            reverse("todo:project_create"),
            {"title": "", "slug": "", "status": Project.Status.PLANNED, "description": ""},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Обязательное поле")

    def test_delete_requires_post(self):
        url = reverse("todo:project_delete", kwargs={"slug": self.project.slug})
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(Project.objects.count(), 1)
        response = self.client.post(url)
        self.assertRedirects(response, reverse("todo:project_list"), fetch_redirect_response=False)
        self.assertEqual(Project.objects.count(), 0)


class TaskViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("user", password="secret12345")
        self.project = Project.objects.create(title="Проект", slug="project", owner=self.user)
        self.task = Task.objects.create(project=self.project, title="Задача")

    def test_toggle_closes_task(self):
        response = self.client.post(reverse("todo:task_toggle", kwargs={"pk": self.task.pk}))
        self.assertEqual(response.status_code, 302)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.DONE)
        self.assertIsNotNone(self.task.completed_at)

    def test_toggle_requires_post(self):
        self.client.get(reverse("todo:task_toggle", kwargs={"pk": self.task.pk}))
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.TODO)

    def test_create_task_with_subtask_formset(self):
        response = self.client.post(
            reverse("todo:task_create", kwargs={"slug": self.project.slug}),
            {
                "project": self.project.pk,
                "title": "Родитель",
                "status": Task.Status.TODO,
                "priority": Task.Priority.NORMAL,
                "estimated_hours": "2.0",
                "description": "",
                "tags": [],
                # formset: одна подзадача, extra=1
                "subtasks-TOTAL_FORMS": "1",
                "subtasks-INITIAL_FORMS": "0",
                "subtasks-MIN_NUM_FORMS": "0",
                "subtasks-MAX_NUM_FORMS": "1000",
                "subtasks-0-title": "Подзадача",
                "subtasks-0-status": Task.Status.TODO,
                "subtasks-0-priority": Task.Priority.LOW,
                "subtasks-0-estimated_hours": "1.0",
            },
        )
        self.assertEqual(response.status_code, 302)
        parent = Task.objects.get(title="Родитель")
        self.assertEqual(parent.subtasks.count(), 1)
