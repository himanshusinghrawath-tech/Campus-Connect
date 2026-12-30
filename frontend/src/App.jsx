import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  CalendarDays,
  Check,
  CircleAlert,
  Clock3,
  Compass,
  Download,
  GraduationCap,
  LayoutDashboard,
  LogOut,
  MapPin,
  Megaphone,
  Pencil,
  Plus,
  Search,
  ShieldCheck,
  Ticket,
  Trash2,
  Users,
  X,
} from "lucide-react";
import {
  formatDate,
  isRegistrationOpen,
  request,
  seatsLeft,
  supabase,
} from "./api.js";

const REFRESH_INTERVAL_MS = 15_000;

function messageOf(error) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

function localDateTime(value) {
  if (!value) {
    return "";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000)
    .toISOString()
    .slice(0, 16);
}

function isoDateTime(value) {
  return value ? new Date(value).toISOString() : null;
}

function App() {
  const [session, setSession] = useState(undefined);
  const [profile, setProfile] = useState(null);
  const [authReady, setAuthReady] = useState(false);
  const [profileLoading, setProfileLoading] = useState(false);
  const [loginRole, setLoginRole] = useState("student");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [authError, setAuthError] = useState("");
  const [authNotice, setAuthNotice] = useState("");
  const [events, setEvents] = useState([]);
  const [registrations, setRegistrations] = useState([]);
  const [myEvents, setMyEvents] = useState([]);
  const [attendees, setAttendees] = useState([]);
  const [attendeesLoading, setAttendeesLoading] = useState(false);
  const [page, setPage] = useState("dashboard");
  const [selectedEvent, setSelectedEvent] = useState(null);
  const [editingEvent, setEditingEvent] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!supabase) {
      setAuthReady(true);
      return undefined;
    }

    let active = true;
    supabase.auth.getSession().then(({ data, error: sessionError }) => {
      if (!active) {
        return;
      }
      if (sessionError) {
        setAuthError(sessionError.message);
      }
      setSession(data.session);
      setAuthReady(true);
    });

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      setSession(nextSession);
      setProfile(null);
      setAuthError("");
    });

    return () => {
      active = false;
      subscription.unsubscribe();
    };
  }, []);

  useEffect(() => {
    if (!session) {
      setProfile(null);
      setProfileLoading(false);
      return undefined;
    }

    let active = true;
    setProfileLoading(true);
    request("/me", session.access_token)
      .then((currentProfile) => {
        if (active) {
          setProfile(currentProfile);
          setAuthError("");
        }
      })
      .catch(async (profileError) => {
        if (!active) {
          return;
        }
        const detail = messageOf(profileError);
        if ([401, 403].includes(profileError.status)) {
          await supabase?.auth.signOut();
        }
        setAuthError(detail);
      })
      .finally(() => {
        if (active) {
          setProfileLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, [session]);

  const refresh = useCallback(async () => {
    if (!session || !profile) {
      return;
    }
    const accessToken = session.access_token;
    setLoading(true);
    setError("");
    try {
      if (profile.role === "student") {
        const [publicEvents, myRegistrations] = await Promise.all([
          request("/events", accessToken),
          request("/me/registrations", accessToken),
        ]);
        setEvents(publicEvents);
        setRegistrations(myRegistrations);
      } else {
        const ownedEvents = await request("/me/events", accessToken);
        setMyEvents(ownedEvents);
        setEvents(ownedEvents);
      }
    } catch (refreshError) {
      setError(messageOf(refreshError));
    } finally {
      setLoading(false);
    }
  }, [session, profile]);

  useEffect(() => {
    if (!session || !profile) {
      return undefined;
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), REFRESH_INTERVAL_MS);
    const refreshOnFocus = () => {
      if (document.visibilityState === "visible") {
        void refresh();
      }
    };
    document.addEventListener("visibilitychange", refreshOnFocus);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshOnFocus);
    };
  }, [session, profile, refresh]);

  useEffect(() => {
    if (!session || profile?.role !== "organizer" || page !== "attendees") {
      setAttendees([]);
      return undefined;
    }
    if (!selectedEvent) {
      return undefined;
    }

    let active = true;
    const loadAttendees = async () => {
      setAttendeesLoading(true);
      try {
        const result = await request(
          `/events/${selectedEvent.id}/registrations`,
          session.access_token,
        );
        if (active) {
          setAttendees(result);
          setError("");
        }
      } catch (attendeeError) {
        if (active) {
          setError(messageOf(attendeeError));
        }
      } finally {
        if (active) {
          setAttendeesLoading(false);
        }
      }
    };

    void loadAttendees();
    const timer = window.setInterval(
      () => void loadAttendees(),
      REFRESH_INTERVAL_MS,
    );
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [session, profile, page, selectedEvent]);

  const runAction = async (action, successMessage) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
      await refresh();
      setNotice(successMessage);
    } catch (actionError) {
      setError(messageOf(actionError));
    } finally {
      setBusy(false);
    }
  };

  const signIn = async (event) => {
    event.preventDefault();
    if (!supabase) {
      setAuthError("Set the Supabase URL and publishable key in frontend/.env.");
      return;
    }
    setAuthError("");
    setAuthNotice("");
    setBusy(true);
    try {
      const { data, error: signInError } = await supabase.auth.signInWithPassword(
        { email: email.trim(), password },
      );
      if (signInError) {
        throw signInError;
      }
      const currentProfile = await request(
        "/me",
        data.session.access_token,
      );
      if (currentProfile.role !== loginRole) {
        await supabase.auth.signOut();
        throw new Error(
          `This account has the ${currentProfile.role} role. Choose that role and sign in again.`,
        );
      }
      setProfile(currentProfile);
      setPassword("");
    } catch (signInError) {
      if ([401, 403].includes(signInError.status)) {
        await supabase.auth.signOut();
      }
      setAuthError(messageOf(signInError));
    } finally {
      setBusy(false);
    }
  };

  const signOut = async (targetRole = null) => {
    setAuthError("");
    setError("");
    if (targetRole) {
      setLoginRole(targetRole);
      setAuthNotice(`Sign in with an existing ${targetRole} account to switch roles.`);
    }
    const { error: signOutError } = await supabase.auth.signOut();
    if (signOutError) {
      setAuthError(signOutError.message);
    }
  };

  const openEvent = (event) => {
    setSelectedEvent(event);
    setPage("event");
    setError("");
  };

  const saveEvent = async (eventPayload) => {
    const accessToken = session.access_token;
    await runAction(
      async () => {
        if (editingEvent) {
          await request(`/events/${editingEvent.id}`, accessToken, {
            method: "PATCH",
            body: JSON.stringify(eventPayload),
          });
        } else {
          await request("/events", accessToken, {
            method: "POST",
            body: JSON.stringify(eventPayload),
          });
        }
        setEditingEvent(null);
        setPage("manage");
      },
      editingEvent ? "Event updated." : "Event created.",
    );
  };

  const updateEventStatus = async (event) => {
    const nextStatus =
      event.status === "closed" || event.status === "draft"
        ? "upcoming"
        : "closed";
    await runAction(
      () =>
        request(`/events/${event.id}`, session.access_token, {
          method: "PATCH",
          body: JSON.stringify({ status: nextStatus }),
        }),
      nextStatus === "closed" ? "Registration closed." : "Event published.",
    );
  };

  const removeEvent = async (event) => {
    const confirmed = window.confirm(
      `Delete "${event.title}" and its registrations? This cannot be undone.`,
    );
    if (!confirmed) {
      return;
    }
    await runAction(
      () =>
        request(`/events/${event.id}`, session.access_token, {
          method: "DELETE",
        }),
      "Event and its registrations deleted.",
    );
  };

  const register = async (event) => {
    await runAction(
      () =>
        request("/registrations", session.access_token, {
          method: "POST",
          body: JSON.stringify({ event_id: event.id }),
        }),
      "You’re registered for this event.",
    );
  };

  const deregister = async (registration) => {
    const eventTitle =
      registration.events?.title ||
      events.find((event) => event.id === registration.event_id)?.title ||
      "this event";
    if (!window.confirm(`Cancel your registration for "${eventTitle}"?`)) {
      return;
    }
    await runAction(
      () =>
        request(`/registrations/${registration.id}`, session.access_token, {
          method: "DELETE",
        }),
      "Registration cancelled and seat released.",
    );
  };

  const openEditor = (event = null) => {
    setEditingEvent(event);
    setPage("create");
    setError("");
  };

  const openAttendees = (event) => {
    setSelectedEvent(event);
    setPage("attendees");
    setError("");
  };

  if (!authReady || profileLoading) {
    return <LoadingScreen label="Preparing your CampusConnect workspace…" />;
  }

  if (!session || !profile) {
    return (
      <LoginScreen
        email={email}
        password={password}
        role={loginRole}
        busy={busy}
        error={authError}
        notice={authNotice}
        onEmail={setEmail}
        onPassword={setPassword}
        onRole={setLoginRole}
        onSubmit={signIn}
      />
    );
  }

  return (
    <div className="app-shell">
      <Header
        profile={profile}
        onSignOut={() => void signOut()}
        onSwitchRole={(role) => void signOut(role)}
      />
      <div className="workspace">
        <Sidebar
          role={profile.role}
          page={page}
          onNavigate={(target) => {
            setPage(target);
            setError("");
            if (target !== "create") {
              setEditingEvent(null);
            }
          }}
        />
        <main className="main-content">
          {(error || notice) && (
            <div className={`feedback ${error ? "feedback-error" : ""}`}>
              {error ? <CircleAlert size={18} /> : <Check size={18} />}
              <span>{error || notice}</span>
              <button
                type="button"
                className="icon-button"
                aria-label="Dismiss message"
                onClick={() => {
                  setError("");
                  setNotice("");
                }}
              >
                <X size={16} />
              </button>
            </div>
          )}
          {loading && (
            <div className="refresh-indicator" role="status">
              <span className="spinner small" />
              Updating live data…
            </div>
          )}
          {profile.role === "student" ? (
            <StudentWorkspace
              page={page}
              profile={profile}
              events={events}
              registrations={registrations}
              selectedEvent={selectedEvent}
              busy={busy}
              onOpenEvent={openEvent}
              onNavigate={setPage}
              onRegister={register}
              onDeregister={deregister}
            />
          ) : (
            <OrganizerWorkspace
              page={page}
              profile={profile}
              events={myEvents}
              selectedEvent={selectedEvent}
              editingEvent={editingEvent}
              attendees={attendees}
              attendeesLoading={attendeesLoading}
              busy={busy}
              onNavigate={(target) => {
                setPage(target);
                if (target !== "create") {
                  setEditingEvent(null);
                }
              }}
              onOpenEvent={openEvent}
              onEdit={openEditor}
              onSave={saveEvent}
              onStatus={updateEventStatus}
              onDelete={removeEvent}
              onAttendees={openAttendees}
              onSelectEvent={setSelectedEvent}
            />
          )}
        </main>
      </div>
    </div>
  );
}

function LoadingScreen({ label }) {
  return (
    <main className="auth-page">
      <div className="auth-card loading-card">
        <div className="brand-mark">
          <CalendarDays size={23} />
        </div>
        <span className="spinner" />
        <p>{label}</p>
      </div>
    </main>
  );
}

function LoginScreen({
  email,
  password,
  role,
  busy,
  error,
  notice,
  onEmail,
  onPassword,
  onRole,
  onSubmit,
}) {
  if (!supabase) {
    return (
      <main className="auth-page">
        <div className="auth-card">
          <Brand />
          <h1>Connect Supabase</h1>
          <p>
            Configure the frontend Supabase URL and publishable key in
            <code> frontend/.env</code>, then restart the Vite server.
          </p>
        </div>
      </main>
    );
  }

  return (
    <main className="auth-page">
      <section className="auth-card">
        <Brand />
        <p className="eyebrow">CAMPUS EVENT PLATFORM</p>
        <h1>Welcome to CampusConnect</h1>
        <p className="muted">
          Sign in with an existing campus account to discover events or manage
          your organization’s events.
        </p>
        {notice && <div className="feedback">{notice}</div>}
        {error && <div className="feedback feedback-error">{error}</div>}
        <div className="role-picker" aria-label="Choose account role">
          <button
            type="button"
            className={role === "student" ? "selected" : ""}
            onClick={() => onRole("student")}
          >
            <GraduationCap size={17} /> Student
          </button>
          <button
            type="button"
            className={role === "organizer" ? "selected" : ""}
            onClick={() => onRole("organizer")}
          >
            <Megaphone size={17} /> Organizer
          </button>
        </div>
        <form className="auth-form" onSubmit={onSubmit}>
          <label>
            Campus email
            <input
              type="email"
              autoComplete="username"
              value={email}
              onChange={(event) => onEmail(event.target.value)}
              placeholder="you@university.edu"
              required
            />
          </label>
          <label>
            Password
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => onPassword(event.target.value)}
              required
            />
          </label>
          <button className="button button-primary full-width" disabled={busy}>
            {busy ? "Signing in…" : `Continue as ${role}`}
          </button>
        </form>
        <p className="auth-footnote">
          Role access is verified against your existing CampusConnect user
          record. New account creation is not enabled.
        </p>
      </section>
    </main>
  );
}

function Brand() {
  return (
    <div className="brand">
      <div className="brand-mark">
        <CalendarDays size={22} />
      </div>
      <span>CampusConnect</span>
    </div>
  );
}

function Header({ profile, onSignOut, onSwitchRole }) {
  return (
    <header className="topbar">
      <Brand />
      <div className="topbar-actions">
        <div className="role-switcher" aria-label="Switch account role">
          <button
            type="button"
            className={profile.role === "student" ? "active" : ""}
            aria-pressed={profile.role === "student"}
            onClick={() => {
              if (profile.role !== "student") {
                onSwitchRole("student");
              }
            }}
          >
            <GraduationCap size={16} /> Student
          </button>
          <button
            type="button"
            className={profile.role === "organizer" ? "active" : ""}
            aria-pressed={profile.role === "organizer"}
            onClick={() => {
              if (profile.role !== "organizer") {
                onSwitchRole("organizer");
              }
            }}
          >
            <Megaphone size={16} /> Organizer
          </button>
        </div>
        <div className="profile-summary">
          <div className="avatar">
            {(profile.email || "?").slice(0, 1).toUpperCase()}
          </div>
          <div className="profile-copy">
            <strong>{profile.email}</strong>
            <span>{profile.role === "student" ? "Student account" : "Organizer account"}</span>
          </div>
        </div>
        <button
          type="button"
          className="icon-button signout-button"
          aria-label="Sign out"
          title="Sign out"
          onClick={onSignOut}
        >
          <LogOut size={18} />
        </button>
      </div>
    </header>
  );
}

function Sidebar({ role, page, onNavigate }) {
  const studentLinks = [
    { id: "dashboard", label: "Dashboard", Icon: LayoutDashboard },
    { id: "discover", label: "Discover Events", Icon: Compass },
    { id: "registrations", label: "My Registrations", Icon: Ticket },
  ];
  const organizerLinks = [
    { id: "dashboard", label: "Dashboard", Icon: LayoutDashboard },
    { id: "manage", label: "Manage Events", Icon: CalendarDays },
    { id: "create", label: "Create Event", Icon: Plus },
    { id: "attendees", label: "Participant Lists", Icon: Users },
  ];
  const links = role === "student" ? studentLinks : organizerLinks;

  return (
    <aside className="sidebar">
      <p className="sidebar-label">
        {role === "student" ? "STUDENT PORTAL" : "ORGANIZER STUDIO"}
      </p>
      <nav aria-label={`${role} navigation`}>
        {links.map(({ id, label, Icon }) => (
          <button
            key={id}
            type="button"
            className={`nav-link ${page === id ? "active" : ""}`}
            onClick={() => onNavigate(id)}
          >
            <Icon size={18} />
            <span>{label}</span>
          </button>
        ))}
      </nav>
      <div className="sidebar-note">
        <strong>{role === "student" ? "Stay in the loop" : "Live event data"}</strong>
        <p>
          {role === "student"
            ? "Event listings and seats refresh automatically."
            : "Your events and registration counts refresh automatically."}
        </p>
      </div>
    </aside>
  );
}

function StudentWorkspace({
  page,
  profile,
  events,
  registrations,
  selectedEvent,
  busy,
  onOpenEvent,
  onNavigate,
  onRegister,
  onDeregister,
}) {
  if (page === "registrations") {
    return (
      <StudentRegistrations
        registrations={registrations}
        events={events}
        onOpenEvent={onOpenEvent}
        onDeregister={onDeregister}
        busy={busy}
      />
    );
  }
  if (page === "event" && selectedEvent) {
    const currentRegistration = registrations.find(
      (registration) => registration.event_id === selectedEvent.id,
    );
    const event =
      events.find((item) => item.id === selectedEvent.id) || selectedEvent;
    return (
      <EventDetails
        event={event}
        registration={currentRegistration}
        busy={busy}
        onBack={() => onNavigate("discover")}
        onRegister={onRegister}
        onDeregister={onDeregister}
      />
    );
  }
  if (page === "discover") {
    return (
      <EventDiscovery
        events={events}
        registrations={registrations}
        onOpenEvent={onOpenEvent}
      />
    );
  }
  return (
    <StudentDashboard
      profile={profile}
      events={events}
      registrations={registrations}
      onOpenEvent={onOpenEvent}
      onNavigate={onNavigate}
    />
  );
}

function StudentDashboard({
  profile,
  events,
  registrations,
  onOpenEvent,
  onNavigate,
}) {
  const upcoming = events
    .filter((event) => ["upcoming", "published"].includes(event.status))
    .slice(0, 3);
  return (
    <section>
      <PageHeading
        title={`Welcome back, ${profile.email.split("@")[0]}`}
        subtitle="Discover upcoming workshops, hackathons, cultural nights, and campus events."
        action={
          <button
            className="button button-primary"
            onClick={() => onNavigate("discover")}
          >
            <Compass size={17} /> Explore Events
          </button>
        }
      />
      <div className="stats-grid">
        <StatCard
          label="Available events"
          value={events.length}
          note="Open to student registration"
          Icon={CalendarDays}
        />
        <StatCard
          label="Your registrations"
          value={registrations.length}
          note="Events you’ve joined"
          Icon={Users}
          tone="blue"
        />
        <StatCard
          label="Upcoming events"
          value={events.filter((event) => event.starts_at && new Date(event.starts_at) > new Date()).length}
          note="With a scheduled date"
          Icon={Clock3}
          tone="violet"
        />
        <StatCard
          label="Open seats"
          value={events.reduce((total, event) => total + (seatsLeft(event) ?? 0), 0)}
          note="Across listed events"
          Icon={Ticket}
          tone="green"
        />
      </div>
      <div className="section-heading">
        <div>
          <h2>Discover campus events</h2>
          <p className="muted">Explore current events and reserve your seat.</p>
        </div>
        <button className="text-button" onClick={() => onNavigate("discover")}>
          View all <ArrowRight size={16} />
        </button>
      </div>
      {upcoming.length ? (
        <EventGrid
          events={upcoming}
          registrations={registrations}
          onOpenEvent={onOpenEvent}
        />
      ) : (
        <EmptyState
          title="No upcoming events yet"
          detail="New events will appear here as organizers publish them."
          Icon={CalendarDays}
        />
      )}
    </section>
  );
}

function EventDiscovery({ events, registrations, onOpenEvent }) {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("All");
  const [sort, setSort] = useState("date");
  const categories = useMemo(
    () => [
      "All",
      ...new Set(events.map((event) => event.category).filter(Boolean)),
    ],
    [events],
  );
  const filteredEvents = useMemo(() => {
    const query = search.trim().toLowerCase();
    return events
      .filter((event) => {
        const matchesCategory =
          category === "All" || event.category === category;
        const haystack = [
          event.title,
          event.category,
          event.venue,
          event.description,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        return matchesCategory && (!query || haystack.includes(query));
      })
      .sort((left, right) => {
        if (sort === "seats") {
          return (seatsLeft(right) ?? 0) - (seatsLeft(left) ?? 0);
        }
        return (
          new Date(left.starts_at || "9999-12-31") -
          new Date(right.starts_at || "9999-12-31")
        );
      });
  }, [events, search, category, sort]);

  return (
    <section>
      <PageHeading
        title="Discover Campus Events"
        subtitle="Browse, filter, and register for events happening across campus."
        trailing={`${filteredEvents.length} of ${events.length} events`}
      />
      <div className="filter-panel">
        <label className="search-field">
          <Search size={18} />
          <span className="visually-hidden">Search events</span>
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search by event name, category, or venue…"
          />
        </label>
        <label className="select-field">
          <span className="visually-hidden">Sort events</span>
          <select value={sort} onChange={(event) => setSort(event.target.value)}>
            <option value="date">Soonest first</option>
            <option value="seats">Most seats available</option>
          </select>
        </label>
        <div className="category-row">
          {categories.map((item) => (
            <button
              key={item}
              type="button"
              className={`category-chip ${category === item ? "selected" : ""}`}
              onClick={() => setCategory(item)}
            >
              {item}
            </button>
          ))}
        </div>
      </div>
      {filteredEvents.length ? (
        <EventGrid
          events={filteredEvents}
          registrations={registrations}
          onOpenEvent={onOpenEvent}
        />
      ) : (
        <EmptyState
          title={events.length ? "No events match those filters" : "No events available"}
          detail={
            events.length
              ? "Try a different search or category."
              : "Published events will appear here when available."
          }
          Icon={Compass}
        />
      )}
    </section>
  );
}

function EventGrid({ events, registrations, onOpenEvent }) {
  const registeredIds = new Set(
    registrations.map((registration) => registration.event_id),
  );
  return (
    <div className="event-grid">
      {events.map((event) => (
        <EventCard
          key={event.id}
          event={event}
          registered={registeredIds.has(event.id)}
          onClick={() => onOpenEvent(event)}
        />
      ))}
    </div>
  );
}

function EventCard({ event, registered, onClick }) {
  const remaining = seatsLeft(event);
  return (
    <article className="event-card">
      <button
        className="event-cover"
        type="button"
        onClick={onClick}
        aria-label={`View ${event.title}`}
        style={
          event.banner_url
            ? { backgroundImage: `url("${event.banner_url}")` }
            : undefined
        }
      >
        {event.category && <span className="event-category">{event.category}</span>}
        <span
          className={`event-status ${
            registered
              ? "status-registered"
              : remaining === 0
                ? "status-full"
                : "status-open"
          }`}
        >
          {registered ? "Registered" : remaining === 0 ? "Full" : event.status}
        </span>
        {!event.banner_url && (
          <span className="cover-mark" aria-hidden="true">
            <CalendarDays size={34} />
          </span>
        )}
      </button>
      <div className="event-card-body">
        <button type="button" className="event-title" onClick={onClick}>
          {event.title}
        </button>
        <p className="event-description">
          {event.description || "Event details and registration information."}
        </p>
        <div className="event-meta">
          <span>
            <CalendarDays size={15} />
            {formatDate(event.starts_at, { time: true })}
          </span>
          {event.venue && (
            <span>
              <MapPin size={15} />
              {event.venue}
            </span>
          )}
          {event.organizer_id && (
            <span>
              <Users size={15} />
              Organizer {event.organizer_id.slice(0, 8)}
            </span>
          )}
        </div>
      </div>
      <div className="event-card-footer">
        <span className="registration-count">
          {event.registration_count || 0}
          {event.capacity == null ? " registered" : ` / ${event.capacity} registered`}
        </span>
        <button type="button" className="text-button" onClick={onClick}>
          Details <ArrowRight size={15} />
        </button>
      </div>
    </article>
  );
}

function EventDetails({
  event,
  registration,
  busy,
  onBack,
  onRegister,
  onDeregister,
}) {
  const open = isRegistrationOpen(event);
  return (
    <section>
      <button className="back-button" onClick={onBack}>
        <ArrowLeft size={17} /> Back to events
      </button>
      <article className="event-detail-hero">
        <div
          className={`detail-cover ${event.banner_url ? "has-image" : ""}`}
          style={
            event.banner_url
              ? { backgroundImage: `url("${event.banner_url}")` }
              : undefined
          }
        >
          {!event.banner_url && <CalendarDays size={56} />}
        </div>
        <div className="detail-title-row">
          <div>
            <div className="chip-line">
              {event.category && <span className="category-chip selected">{event.category}</span>}
              <span className="status-pill">{event.status}</span>
            </div>
            <h1>{event.title}</h1>
            <p className="muted">Campus event</p>
          </div>
          {registration ? (
            <button
              className="button button-secondary"
              disabled={busy}
              onClick={() => onDeregister(registration)}
            >
              Cancel registration
            </button>
          ) : (
            <button
              className="button button-primary"
              disabled={busy || !open}
              onClick={() => onRegister(event)}
            >
              <Check size={17} />
              {busy ? "Saving…" : open ? "Register for Event" : "Registration closed"}
            </button>
          )}
        </div>
      </article>
      <div className="detail-columns">
        <section className="panel detail-copy">
          <h2>About this event</h2>
          <p>{event.description || "The organizer has not added a description yet."}</p>
          <div className="detail-logistics">
            <span><CalendarDays size={17} /><strong>Date and time</strong><small>{formatDate(event.starts_at, { time: true })}</small></span>
            <span><MapPin size={17} /><strong>Venue</strong><small>{event.venue || "To be announced"}</small></span>
            <span><Clock3 size={17} /><strong>Registration deadline</strong><small>{formatDate(event.registration_deadline, { time: true })}</small></span>
          </div>
        </section>
        <aside className="panel capacity-panel">
          <h2>Event logistics</h2>
          <div className="capacity-line">
            <span>Capacity</span>
            <strong>
              {event.registration_count || 0}
              {event.capacity == null ? " registered" : ` / ${event.capacity}`}
            </strong>
          </div>
          {event.capacity != null && (
            <>
              <div className="progress-track">
                <span
                  style={{
                    width: `${Math.min(
                      100,
                      ((event.registration_count || 0) / event.capacity) * 100,
                    )}%`,
                  }}
                />
              </div>
              <p className="muted">
                {seatsLeft(event)} {seatsLeft(event) === 1 ? "seat" : "seats"} remaining
              </p>
            </>
          )}
        </aside>
      </div>
    </section>
  );
}

function StudentRegistrations({
  registrations,
  events,
  onOpenEvent,
  onDeregister,
  busy,
}) {
  return (
    <section>
      <PageHeading
        title="My Registrations"
        subtitle="Review the events you’ve joined and manage your seats."
      />
      {registrations.length ? (
        <div className="panel registration-list">
          {registrations.map((registration) => {
            const event =
              registration.events ||
              events.find((item) => item.id === registration.event_id);
            return (
              <div className="registration-row" key={registration.id}>
                <div className="date-badge">
                  <CalendarDays size={18} />
                </div>
                <div className="registration-info">
                  <strong>{event?.title || "Campus event"}</strong>
                  <span>{formatDate(event?.starts_at, { time: true })}</span>
                </div>
                {event && (
                  <span className="status-pill">{event.status}</span>
                )}
                <button
                  className="button button-secondary"
                  disabled={busy}
                  onClick={() => onDeregister(registration)}
                >
                  Cancel
                </button>
                {event && (
                  <button
                    className="icon-button"
                    aria-label={`View ${event.title}`}
                    onClick={() => onOpenEvent(event)}
                  >
                    <ArrowRight size={18} />
                  </button>
                )}
              </div>
            );
          })}
        </div>
      ) : (
        <EmptyState
          title="No registrations yet"
          detail="Browse events and register to see them listed here."
          Icon={Ticket}
        />
      )}
    </section>
  );
}

function OrganizerWorkspace({
  page,
  profile,
  events,
  selectedEvent,
  editingEvent,
  attendees,
  attendeesLoading,
  busy,
  onNavigate,
  onOpenEvent,
  onEdit,
  onSave,
  onStatus,
  onDelete,
  onAttendees,
  onSelectEvent,
}) {
  if (page === "create") {
    return (
      <EventForm
        event={editingEvent}
        busy={busy}
        onCancel={() => onNavigate("manage")}
        onSave={onSave}
      />
    );
  }
  if (page === "attendees") {
    return (
      <AttendeeList
        events={events}
        event={selectedEvent}
        attendees={attendees}
        loading={attendeesLoading}
        onSelectEvent={onSelectEvent}
        onBack={() => onNavigate("manage")}
      />
    );
  }
  if (page === "manage") {
    return (
      <ManageEvents
        events={events}
        onOpenEvent={onOpenEvent}
        onEdit={onEdit}
        onStatus={onStatus}
        onDelete={onDelete}
        onAttendees={onAttendees}
      />
    );
  }
  if (page === "event" && selectedEvent) {
    return (
      <OrganizerEventDetails
        event={selectedEvent}
        onBack={() => onNavigate("manage")}
        onEdit={() => onEdit(selectedEvent)}
        onAttendees={() => onAttendees(selectedEvent)}
      />
    );
  }
  return (
    <OrganizerDashboard
      profile={profile}
      events={events}
      onNavigate={onNavigate}
      onEdit={onEdit}
      onAttendees={onAttendees}
    />
  );
}

function OrganizerDashboard({ profile, events, onNavigate, onEdit, onAttendees }) {
  const totalRegistrations = events.reduce(
    (total, event) => total + (event.registration_count || 0),
    0,
  );
  const openEvents = events.filter((event) =>
    ["upcoming", "published"].includes(event.status),
  ).length;
  const nextEvent = [...events]
    .filter((event) => event.starts_at)
    .sort((a, b) => new Date(a.starts_at) - new Date(b.starts_at))[0];
  return (
    <section>
      <PageHeading
        title="Organizer Dashboard"
        subtitle="Manage your events, track registrations, and review attendee lists."
        action={
          <button
            className="button button-primary"
            onClick={() => onNavigate("create")}
          >
            <Plus size={18} /> Create Event
          </button>
        }
      />
      <div className="stats-grid">
        <StatCard label="Events created" value={events.length} note="Owned by your account" Icon={CalendarDays} />
        <StatCard label="Total participants" value={totalRegistrations} note="Across your events" Icon={Users} tone="blue" />
        <StatCard label="Open events" value={openEvents} note="Accepting registrations" Icon={Compass} tone="violet" />
        <StatCard label="Next event" value={nextEvent ? formatDate(nextEvent.starts_at) : "—"} note={nextEvent?.title || "No date scheduled"} Icon={Clock3} tone="green" />
      </div>
      <div className="section-heading">
        <div>
          <h2>Your events</h2>
          <p className="muted">{profile.email}</p>
        </div>
        <button className="text-button" onClick={() => onNavigate("manage")}>
          Manage all <ArrowRight size={16} />
        </button>
      </div>
      {events.length ? (
        <div className="panel compact-event-list">
          {events.slice(0, 4).map((event) => (
            <div className="compact-event-row" key={event.id}>
              <div className="date-badge"><CalendarDays size={18} /></div>
              <div className="registration-info">
                <strong>{event.title}</strong>
                <span>{formatDate(event.starts_at, { time: true })}</span>
              </div>
              <span className="status-pill">{event.status}</span>
              <span className="registration-count">
                {event.registration_count || 0} / {event.capacity ?? "∞"}
              </span>
              <button className="icon-button" title="View participants" onClick={() => onAttendees(event)}>
                <Users size={17} />
              </button>
              <button className="icon-button" title="Edit event" onClick={() => onEdit(event)}>
                <Pencil size={17} />
              </button>
            </div>
          ))}
        </div>
      ) : (
        <EmptyState
          title="No events yet"
          detail="Create an event to publish it to the student discovery feed."
          Icon={CalendarDays}
        />
      )}
    </section>
  );
}

function ManageEvents({ events, onOpenEvent, onEdit, onStatus, onDelete, onAttendees }) {
  return (
    <section>
      <PageHeading
        title="Manage Events"
        subtitle="Monitor registration progress, edit event details, and review attendee lists."
        action={
          <button className="button button-primary" onClick={() => onEdit(null)}>
            <Plus size={18} /> Create Event
          </button>
        }
      />
      {events.length ? (
        <div className="panel table-panel">
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Event name</th>
                  <th>Date</th>
                  <th>Registrations</th>
                  <th>Capacity</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {events.map((event) => (
                  <tr key={event.id}>
                    <td>
                      <button className="table-title" onClick={() => onOpenEvent(event)}>
                        {event.title}
                      </button>
                    </td>
                    <td>{formatDate(event.starts_at)}</td>
                    <td>{event.registration_count || 0}</td>
                    <td>{event.capacity ?? "—"}</td>
                    <td><span className="status-pill">{event.status}</span></td>
                    <td>
                      <div className="table-actions">
                        <button className="text-button" onClick={() => onAttendees(event)}>Participants</button>
                        <button className="icon-button" aria-label={`Edit ${event.title}`} onClick={() => onEdit(event)}>
                          <Pencil size={16} />
                        </button>
                        <button
                          className="icon-button"
                          aria-label={event.status === "closed" ? `Reopen ${event.title}` : `Close ${event.title}`}
                          title={event.status === "closed" ? "Reopen registrations" : "Close registrations"}
                          onClick={() => onStatus(event)}
                        >
                          {event.status === "closed" ? <Check size={16} /> : <ShieldCheck size={16} />}
                        </button>
                        <button className="icon-button danger-icon" aria-label={`Delete ${event.title}`} onClick={() => onDelete(event)}>
                          <Trash2 size={16} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <EmptyState
          title="No events to manage"
          detail="Create your first event to start receiving student registrations."
          Icon={CalendarDays}
        />
      )}
    </section>
  );
}

function EventForm({ event, busy, onCancel, onSave }) {
  const [form, setForm] = useState(() => ({
    title: event?.title || "",
    category: event?.category || "",
    description: event?.description || "",
    banner_url: event?.banner_url || "",
    starts_at: localDateTime(event?.starts_at),
    ends_at: localDateTime(event?.ends_at),
    venue: event?.venue || "",
    capacity: event?.capacity ?? 50,
    registration_deadline: localDateTime(event?.registration_deadline),
    status: event?.status || "upcoming",
  }));
  const [formError, setFormError] = useState("");
  const update = (field) => (change) =>
    setForm((current) => ({ ...current, [field]: change.target.value }));

  const submit = async (submitStatus) => {
    setFormError("");
    if (!form.title.trim()) {
      setFormError("Add an event title.");
      return;
    }
    if (!Number.isInteger(Number(form.capacity)) || Number(form.capacity) < 1) {
      setFormError("Capacity must be a positive whole number.");
      return;
    }
    if (
      form.starts_at &&
      form.ends_at &&
      new Date(form.ends_at) <= new Date(form.starts_at)
    ) {
      setFormError("End time must be after the start time.");
      return;
    }
    try {
      await onSave({
        title: form.title.trim(),
        category: form.category.trim() || null,
        description: form.description.trim() || null,
        banner_url: form.banner_url.trim() || null,
        starts_at: isoDateTime(form.starts_at),
        ends_at: isoDateTime(form.ends_at),
        venue: form.venue.trim() || null,
        capacity: Number(form.capacity),
        registration_deadline: isoDateTime(form.registration_deadline),
        status: event ? form.status : submitStatus,
      });
    } catch (saveError) {
      setFormError(messageOf(saveError));
    }
  };

  return (
    <section>
      <button className="back-button" onClick={onCancel}>
        <ArrowLeft size={17} /> Back to events
      </button>
      <PageHeading
        title={event ? "Edit Event" : "Create New Event"}
        subtitle="Add event details for the campus discovery feed."
      />
      <form className="panel event-form" onSubmit={(submitEvent) => submitEvent.preventDefault()}>
        {formError && <div className="feedback feedback-error">{formError}</div>}
        <div className="form-grid">
          <label className="form-field span-two">
            Event title
            <input value={form.title} onChange={update("title")} maxLength={200} required />
          </label>
          <label className="form-field">
            Category
            <input value={form.category} onChange={update("category")} placeholder="Technology, Sports…" />
          </label>
          <label className="form-field span-three">
            Event description
            <textarea value={form.description} onChange={update("description")} rows={4} />
          </label>
          <label className="form-field span-three">
            Banner image URL
            <input
              type="url"
              value={form.banner_url}
              onChange={update("banner_url")}
              placeholder="https://…"
            />
            <small>Use an HTTPS image URL. Leave empty to use the CampusConnect cover.</small>
          </label>
          {form.banner_url && (
            <div className="banner-preview span-three">
              <img src={form.banner_url} alt="Event banner preview" />
            </div>
          )}
          <label className="form-field">
            Event date and time
            <input type="datetime-local" value={form.starts_at} onChange={update("starts_at")} />
          </label>
          <label className="form-field">
            End date and time
            <input type="datetime-local" value={form.ends_at} onChange={update("ends_at")} />
          </label>
          <label className="form-field">
            Venue / location
            <input value={form.venue} onChange={update("venue")} placeholder="Engineering Hall 101" />
          </label>
          <label className="form-field">
            Maximum participant capacity
            <input
              type="number"
              min="1"
              step="1"
              value={form.capacity}
              onChange={update("capacity")}
              required
            />
          </label>
          <label className="form-field">
            Registration deadline
            <input
              type="datetime-local"
              value={form.registration_deadline}
              onChange={update("registration_deadline")}
            />
          </label>
          {event && (
            <label className="form-field">
              Event status
              <select value={form.status} onChange={update("status")}>
                <option value="draft">Draft</option>
                <option value="upcoming">Upcoming / published</option>
                <option value="published">Published</option>
                <option value="closed">Closed</option>
                <option value="completed">Completed</option>
              </select>
            </label>
          )}
        </div>
        <div className="form-footer">
          <button type="button" className="button button-secondary" onClick={onCancel}>
            Cancel
          </button>
          {!event && (
            <button type="button" className="button button-secondary" disabled={busy} onClick={() => void submit("draft")}>
              Save Draft
            </button>
          )}
          <button
            type="button"
            className="button button-primary"
            disabled={busy}
            onClick={() => void submit(event ? form.status : "upcoming")}
          >
            {busy ? "Saving…" : event ? "Save Changes" : "Publish Event"}
          </button>
        </div>
      </form>
    </section>
  );
}

function AttendeeList({
  events,
  event,
  attendees,
  loading,
  onSelectEvent,
  onBack,
}) {
  const selected = event || events[0] || null;
  useEffect(() => {
    if (!event && events[0]) {
      onSelectEvent(events[0]);
    }
  }, [event, events, onSelectEvent]);

  const exportCsv = () => {
    if (!selected) {
      return;
    }
    const rows = [
      ["Email", "User ID", "Registration date"],
      ...attendees.map((registration) => [
        registration.users?.email || "",
        registration.user_id,
        registration.created_at || "",
      ]),
    ];
    const csv = rows
      .map((row) =>
        row
          .map((value) => {
            const text = String(value);
            const safe = /^[\t\r\n ]*[=+\-@]/.test(text) ? `'${text}` : text;
            return `"${safe.replaceAll('"', '""')}"`;
          })
          .join(","),
      )
      .join("\r\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${selected.title.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}-participants.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  if (!selected) {
    return (
      <section>
        <PageHeading title="Participant Lists" subtitle="Select an event to view registrations." />
        <EmptyState title="No events yet" detail="Participant lists appear after you create an event." Icon={Users} />
      </section>
    );
  }

  return (
    <section>
      <button className="back-button" onClick={onBack}>
        <ArrowLeft size={17} /> Back to events
      </button>
      <PageHeading
        title={`${selected.title} — Participants`}
        subtitle={`${attendees.length} registered of ${selected.capacity ?? "unlimited"} capacity.`}
        action={
          <button className="button button-secondary" onClick={exportCsv} disabled={!attendees.length}>
            <Download size={17} /> Export CSV
          </button>
        }
      />
      <div className="filter-panel attendee-toolbar">
        <label className="select-field">
          <span className="visually-hidden">Choose event</span>
          <select
            value={selected.id}
            onChange={(change) =>
              onSelectEvent(events.find((item) => item.id === change.target.value))
            }
          >
            {events.map((item) => (
              <option key={item.id} value={item.id}>{item.title}</option>
            ))}
          </select>
        </label>
        <span className="muted">{loading ? "Refreshing attendee list…" : "Automatically refreshed"}</span>
      </div>
      {attendees.length ? (
        <div className="panel table-panel">
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Student email</th>
                  <th>Account ID</th>
                  <th>Registration date</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {attendees.map((registration) => (
                  <tr key={registration.id}>
                    <td>{registration.users?.email || "Email unavailable"}</td>
                    <td className="mono">{registration.user_id}</td>
                    <td>{formatDate(registration.created_at, { time: true })}</td>
                    <td><span className="status-pill status-open">Registered</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <EmptyState
          title="No registrations yet"
          detail="Student registrations will show up here as they come in."
          Icon={Users}
        />
      )}
    </section>
  );
}

function OrganizerEventDetails({ event, onBack, onEdit, onAttendees }) {
  return (
    <section>
      <button className="back-button" onClick={onBack}>
        <ArrowLeft size={17} /> Back to events
      </button>
      <PageHeading
        title={event.title}
        subtitle="Organizer event overview"
        action={
          <>
            <button className="button button-secondary" onClick={onAttendees}>
              <Users size={17} /> Participants
            </button>
            <button className="button button-primary" onClick={onEdit}>
              <Pencil size={17} /> Edit Event
            </button>
          </>
        }
      />
      <div className="stats-grid">
        <StatCard label="Registered students" value={event.registration_count || 0} note="Current registrations" Icon={Users} />
        <StatCard label="Capacity" value={event.capacity ?? "Unlimited"} note="Maximum student seats" Icon={Ticket} tone="blue" />
        <StatCard label="Status" value={event.status} note="Registration availability" Icon={ShieldCheck} tone="violet" />
        <StatCard label="Event date" value={formatDate(event.starts_at)} note={event.venue || "Venue not set"} Icon={CalendarDays} tone="green" />
      </div>
      <div className="panel detail-copy">
        <h2>Event description</h2>
        <p>{event.description || "No description has been added."}</p>
      </div>
    </section>
  );
}

function PageHeading({ title, subtitle, action, trailing }) {
  return (
    <div className="page-heading">
      <div>
        <h1>{title}</h1>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {action || trailing ? (
        <div className="heading-action">
          {action}
          {trailing && <span className="mono muted">{trailing}</span>}
        </div>
      ) : null}
    </div>
  );
}

function StatCard({ label, value, note, Icon, tone = "purple" }) {
  return (
    <article className="stat-card">
      <div className="stat-top">
        <span>{label}</span>
        <span className={`stat-icon ${tone}`}><Icon size={18} /></span>
      </div>
      <strong className="stat-value">{value}</strong>
      <span className="stat-note">{note}</span>
    </article>
  );
}

function EmptyState({ title, detail, Icon }) {
  return (
    <div className="empty-state panel">
      <span className="empty-icon"><Icon size={25} /></span>
      <h2>{title}</h2>
      <p>{detail}</p>
    </div>
  );
}

export default App;
