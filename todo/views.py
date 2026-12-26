"""FBV-представления модуля 4: CRUD с формами, PRG и сообщениями."""

from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.contrib.auth import login as auth_login
from django.contrib.auth.views import LoginView
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.contrib.auth.decorators import login_required
from .forms import ProjectForm, SubtaskFormSet, TaskForm, RegisterForm
from .models import Project, Task


class TodoLoginView(LoginView):
    """Вход: стандартный LoginView + приветствие после успешного входа."""

    template_name = "registration/login.html"
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, f"С возвращением, {self.request.user.username}!")
        return response


def _safe_next(request, default="/"):
    """Следующий адрес после входа/регистрации — только свой хост."""
    next_url = request.POST.get("next") or request.GET.get("next") or ""
    if next_url and url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}
    ):
        return next_url
    return default


def register(request):
    """Регистрация нового пользователя с автологином."""
    if request.user.is_authenticated:
        return redirect("todo:project_list")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        auth_login(request, user)
        messages.success(request, f"Добро пожаловать, {user.username}!")
        return redirect(_safe_next(request, default=reverse("todo:project_list")))
    return render(
        request,
        "registration/register.html",
        {"form": form, "next": request.GET.get("next", "")},
    )


def project_list(request):
    """Список проектов с фильтром по статусу: ?status=active."""
    projects = Project.objects.select_related("owner").annotate(task_count=Count("tasks"))

    status = request.GET.get("status")
    if status in Project.Status.values:
        projects = projects.filter(status=status)

    context = {
        "projects": projects,
        "statuses": Project.Status.choices,
        "current_status": status,
    }
    return render(request, "todo/project_list.html", context)


def project_detail(request, slug: str):
    project = get_object_or_404(Project.objects.select_related("owner"), slug=slug)
    # Без prefetch шаблон сделает по запросу на каждую задачу — это N+1.
    tasks = (
        project.tasks.filter(parent__isnull=True)
        .select_related("assignee")
        .prefetch_related("subtasks", "tags")
    )
    context = {"project": project, "tasks": tasks}
    return render(request, "todo/project_detail.html", context)


@login_required
def project_create(request):
    form = ProjectForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        project = form.save(commit=False)
        # Модуль 5 добавит вход и права. Пока просто запоминаем автора, если он есть.
        if request.user.is_authenticated:
            project.owner = request.user
        project.save()
        form.save_m2m()
        messages.success(request, f"Проект «{project.title}» создан.")
        return redirect(project)  # PRG: Post → Redirect → Get

    return render(request, "todo/project_form.html", {"form": form, "is_new": True})

@login_required
def project_update(request, slug: str):
    project = get_object_or_404(Project, slug=slug)
    form = ProjectForm(request.POST or None, instance=project)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Изменения сохранены.")
        return redirect(project)

    return render(request, "todo/project_form.html", {"form": form, "project": project, "is_new": False})

@login_required
def project_delete(request, slug: str):
    project = get_object_or_404(Project, slug=slug)
    if request.method == "POST":
        title = project.title
        project.delete()
        messages.warning(request, f"Проект «{title}» удалён вместе со всеми задачами.")
        return redirect("todo:project_list")

    return render(request, "todo/confirm_delete.html", {"project": project})

@login_required
def task_create(request, slug: str):
    project = get_object_or_404(Project, slug=slug)
    form = TaskForm(request.POST or None, initial={"project": project})

    if request.method == "POST":
        form = TaskForm(request.POST)
        if form.is_valid():
            task = form.save(commit=False)
            task.project = project
            task.parent = None
            formset = SubtaskFormSet(request.POST, instance=task, form_kwargs={"parent": task})
            if formset.is_valid():
                task.save()
                form.save_m2m()
                formset.save()
                messages.success(request, f"Задача «{task.title}» добавлена.")
                return redirect(project)
        else:
            # Formset всё равно нужно показать, чтобы не потерять введённые данные.
            formset = SubtaskFormSet(request.POST, form_kwargs={"parent": Task(project=project)})
    else:
        formset = SubtaskFormSet(form_kwargs={"parent": Task(project=project)})

    context = {"form": form, "formset": formset, "project": project, "is_new": True}
    return render(request, "todo/task_form.html", context)

@login_required
def task_update(request, pk: int):
    task = get_object_or_404(Task.objects.select_related("project"), pk=pk)
    form = TaskForm(request.POST or None, instance=task)
    formset = SubtaskFormSet(request.POST or None, instance=task, form_kwargs={"parent": task})

    if request.method == "POST" and form.is_valid() and formset.is_valid():
        task = form.save()
        formset.save()
        messages.success(request, "Задача обновлена.")
        return redirect(task.project)

    context = {"form": form, "formset": formset, "task": task, "project": task.project, "is_new": False}
    return render(request, "todo/task_form.html", context)

@login_required
def task_delete(request, pk: int):
    task = get_object_or_404(Task.objects.select_related("project"), pk=pk)
    if request.method == "POST":
        project = task.project
        task.delete()
        messages.warning(request, f"Задача «{task.title}» удалена.")
        return redirect(project)

    return render(request, "todo/confirm_delete.html", {"task": task, "project": task.project})

@login_required
def task_toggle(request, pk: int):
    """Быстрое закрытие/переоткрытие задачи. Только POST — это меняет данные."""
    task = get_object_or_404(Task, pk=pk)
    if request.method == "POST":
        if task.status == Task.Status.DONE:
            task.status = Task.Status.TODO
            task.completed_at = None
            messages.info(request, f"Задача «{task.title}» снова в работе.")
        else:
            task.status = Task.Status.DONE
            task.completed_at = timezone.now()
            messages.success(request, f"Задача «{task.title}» закрыта.")
        task.save(update_fields=["status", "completed_at", "updated_at"])
    return redirect(task.project)
