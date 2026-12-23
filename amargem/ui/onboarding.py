"""Apresentação da primeira execução: curta, opcional e mostrada uma única vez."""

from typing import TYPE_CHECKING

from gi.repository import Adw, GObject, Gtk

from .. import APP_ID, APP_NAME, autostart, entrelinhas
from ..i18n import _
from ..models import STYLE_LABELS, STYLES, Note
from ..palette import COLORS
from .appearance import COLOR_HINTS, Choice
from .integration import ExtensionRow
from .looks import apply_look
from .modal import AuxiliaryWindow
from .pickers import ColorPicker

if TYPE_CHECKING:
    from .main_window import MainWindow

PAGE_WIDTH = 460


class NoteSample(Gtk.Box):
    """Uma nota sobre um pedaço de papel de parede, com a aparência escolhida."""

    def __init__(self) -> None:
        super().__init__(css_classes=["sample-desk"])
        self._title = Gtk.Label(label=_("À margem do livro"), xalign=0, css_classes=["card-title"])
        text = Gtk.Label(
            label=_("Voltar ao capítulo dois.\nQuem escreveu esta anotação?"), xalign=0)
        self._note = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True,
                             halign=Gtk.Align.CENTER, width_request=250,
                             css_classes=["note-card", "sample-note"])
        self._note.append(self._title)
        self._note.append(text)
        self.append(self._note)

    def show(self, color: str, style: str) -> None:
        # A opacidade do Vidro nas notas novas também deixa o fundo aparecer.
        apply_look(self._note, Note(color=color, style=style))


class OnboardingWindow(AuxiliaryWindow):
    def __init__(self, central: "MainWindow"):
        super().__init__(central, title=APP_NAME, default_width=580, default_height=660,
                         width_request=420, height_request=360)
        self.central = central
        self.config = central.config
        self._found = entrelinhas.detect()
        self._pages = [self._intro(), self._look(), self._desktop(), self._startup(),
                       self._companion()]
        self._position = 0
        self._stack = Gtk.Stack(
            vexpand=True, transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
            transition_duration=180 if self.config["animations"] else 0,
            vhomogeneous=False, hhomogeneous=False,
        )
        for index, page in enumerate(self._pages):
            self._stack.add_named(page, str(index))
        self._back = Gtk.Button(label=_("Voltar"), css_classes=["flat"])
        self._back.connect("clicked", lambda _button: self._go(-1))
        self._next = Gtk.Button(css_classes=["suggested-action"])
        self._next.connect("clicked", lambda _button: self._go(1))
        self._dots = Gtk.Label(css_classes=["dim-label", "caption"])
        actions = Gtk.CenterBox(margin_start=18, margin_end=18, margin_top=12, margin_bottom=18)
        actions.set_start_widget(self._back)
        actions.set_center_widget(self._dots)
        actions.set_end_widget(self._next)
        self._skip = Gtk.Button(label=_("Pular"), css_classes=["flat"])
        self._skip.connect("clicked", lambda _button: self.close())
        header = Adw.HeaderBar(show_title=False, show_end_title_buttons=False,
                               show_start_title_buttons=False)
        header.pack_end(self._skip)
        view = Adw.ToolbarView(content=self._stack)
        view.add_top_bar(header)
        view.add_bottom_bar(actions)
        self.set_content(view)
        self.set_default_widget(self._next)
        # Fechar de qualquer maneira conta como visto: a apresentação não volta sozinha.
        self.connect("close-request", lambda _window: self.config.update(
            {"onboarding_done": True, "entrelinhas_suggested": True}) or False)
        self._go(0)

    def _go(self, step: int) -> None:
        if self._position + step >= len(self._pages):
            self.close()
            return
        self._position = max(0, self._position + step)
        last = self._position == len(self._pages) - 1
        self._stack.set_visible_child_name(str(self._position))
        self._back.set_visible(self._position > 0)
        self._dots.set_label(f"{self._position + 1} / {len(self._pages)}")
        # Invisível em vez de removido: o cabeçalho mantém a altura em todas as páginas.
        self._skip.set_opacity(0 if last else 1)
        self._skip.set_sensitive(not last)
        self._next.set_label(
            _("Começar") if self._position == 0 else _("Concluir") if last else _("Continuar"))
        self._next.grab_focus()

    @staticmethod
    def _page(title: str, text: str, *widgets: Gtk.Widget,
              icon: Gtk.Image | None = None) -> Gtk.ScrolledWindow:
        """Rola quando a janela é baixa demais, em vez de cortar o conteúdo."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, valign=Gtk.Align.CENTER,
                       margin_start=20, margin_end=20, margin_top=12, margin_bottom=24)
        if icon:
            page.append(icon)
        page.append(Gtk.Label(label=title, css_classes=["serif-title", "title-1"], wrap=True,
                              justify=Gtk.Justification.CENTER))
        page.append(Gtk.Label(label=text, wrap=True, justify=Gtk.Justification.CENTER,
                              css_classes=["body"], max_width_chars=46, margin_bottom=6))
        for widget in widgets:
            page.append(widget)
        return Gtk.ScrolledWindow(
            child=Adw.Clamp(child=page, maximum_size=PAGE_WIDTH + 40),
            hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, vexpand=True,
        )

    def _intro(self) -> Gtk.Widget:
        return self._page(
            APP_NAME,
            _("Pequenas anotações para grandes ideias.\n\nEscreva uma nota, deixe-a sobre a área "
              "de trabalho e volte a ela quando precisar. Tudo é salvo sozinho, só neste "
              "computador."),
            icon=Gtk.Image(icon_name=APP_ID, pixel_size=128, halign=Gtk.Align.CENTER),
        )

    @staticmethod
    def _field(label: str, *widgets: Gtk.Widget) -> Gtk.Box:
        field = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        field.append(Gtk.Label(label=label, xalign=0, css_classes=["heading"]))
        for widget in widgets:
            field.append(widget)
        return field

    def _look(self) -> Gtk.Widget:
        self._sample = NoteSample()
        theme = Choice(
            [("system", {"label": _("Sistema")}), ("light", {"label": _("Claro")}),
             ("dark", {"label": _("Escuro")})],
            lambda value: self.config.update({"theme": value}),
        )
        theme.select(self.config["theme"])
        self._styles = Choice([(name, {"label": STYLE_LABELS[name]}) for name in STYLES],
                              lambda value: self._choose(default_style=value))
        self._styles.select(self.config["default_style"])
        self._colors = ColorPicker(lambda color: self._choose(default_color=color),
                                   columns=len(COLORS) + 1)
        self._colors.set_halign(Gtk.Align.START)
        self._hint = Gtk.Label(xalign=0, wrap=True, css_classes=["caption", "dim-label"])
        manager = Adw.StyleManager.get_default()
        handler = manager.connect("notify::dark", self._show_dark)
        self.connect("destroy", lambda _window: manager.disconnect(handler))
        self._show_dark(manager)
        page = self._page(
            _("Do seu jeito"), _("Escolha o ponto de partida. Cada nota pode ter outra aparência."),
            self._sample, self._field(_("Tema do aplicativo"), theme),
            self._field(_("Estilo das novas notas"), self._styles),
            self._field(_("Cor inicial"), self._colors, self._hint),
        )
        self._choose()
        return page

    def _show_dark(self, manager: Adw.StyleManager, _property: GObject.ParamSpec | None = None) -> None:
        (self._sample.add_css_class if manager.get_dark()
         else self._sample.remove_css_class)("dark")

    def _choose(self, **changes: str) -> None:
        self.config.update(changes)
        color, style = self.config["default_color"], self.config["default_style"]
        self._colors.select(color)
        self._colors.set_style(style)
        # A legenda ocupa sempre uma linha: trocar de estilo não move os controles.
        self._hint.set_label(COLOR_HINTS.get(style, ""))
        self._sample.show(color, style)

    def _desktop(self) -> Gtk.Widget:
        group = Adw.PreferencesGroup(hexpand=True)
        group.add(ExtensionRow(self.central.app))
        return self._page(
            _("Sobre o papel de parede"),
            _("Uma pequena extensão do GNOME mantém as notas na área de trabalho, abaixo das "
              "janelas. Sem ela, as notas abrem em janelas comuns."), group,
        )

    def _startup(self) -> Gtk.Widget:
        row = Adw.SwitchRow(title=_("Iniciar com o sistema"), active=autostart.is_enabled())
        row.connect("notify::active", lambda row, _p: autostart.set_enabled(row.get_active()))
        group = Adw.PreferencesGroup(hexpand=True)
        group.add(row)
        return self._page(
            _("Sempre por perto"),
            _("Ao entrar na sessão, suas notas voltam ao lugar e os lembretes chegam na hora."),
            group,
        )

    def _companion(self) -> Gtk.Widget:
        if self._found:
            return self._page(
                _("Junto do Entrelinhas"),
                _("Quando uma nota pedir mais espaço, escolha “Continuar no Entrelinhas” no menu "
                  "dela. O documento e a nota continuam vinculados."),
            )
        visit = Gtk.Button(label=_("Conhecer o Entrelinhas"), halign=Gtk.Align.CENTER,
                           css_classes=["pill"])
        visit.connect("clicked", lambda _button: Gtk.UriLauncher.new(entrelinhas.WEBSITE).launch(
            self, None, None))
        return self._page(
            _("Conheça também o Entrelinhas"),
            _("Algumas ideias precisam de um pouco mais de espaço.\n\nContinue suas anotações no "
              "Entrelinhas, um editor de textos feito para acompanhar seus pensamentos."), visit,
        )
