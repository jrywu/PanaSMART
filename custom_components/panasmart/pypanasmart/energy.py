"""Energy meter and hourly power log for one appliance.

Two sources feed the meter:

* local: the appliance's lifetime energy counter, read from its Wi-Fi module
  on the LAN (AC service 0x28, dehumidifier service 0x1D), in 0.1 kWh steps.
  Deltas are exact, so nothing needs calibrating, and a restored counter
  also covers the time Home Assistant was down.
* cloud: Panasonic's hourly power log (PowerGetCTAreaLog). Each fetch is
  compared hour by hour with what was already counted for that hour, so a
  bucket that the cloud fills in late is picked up on a later fetch.

The meter only ever goes up. It is pure Python with no I/O, so it can be
tested on its own; the appliance class feeds it.
"""
import datetime
import logging

_LOGGER = logging.getLogger(__name__)

COUNTER_SERVICE = {1: 0x28, 4: 0x1D}  # device type -> lifetime counter
COUNTER_KWH = 0.1
# Old CZ-T006 modules (fw 1.0.0) report 19999 and never move it, and
# 0xFFFF means "no value". Skipping one real 19999 reading loses nothing,
# because the next reading is counted from the last good one.
COUNTER_INVALID = (19999, 0xFFFF)
COUNTER_WRAP = 0x10000
# A jump bigger than this (in counter steps) is taken as a reset, not use.
COUNTER_MAX_STEP = 2000
LOG_HOURS = 48
HOUR_FORMAT = '%Y-%m-%dT%H'

SOURCE_LOCAL = 'local'
SOURCE_CLOUD = 'cloud'


def counter_service(device_type):
    """Service code of the lifetime energy counter for a device type."""
    return COUNTER_SERVICE.get(device_type)


def counter_valid(value):
    """True when a raw counter value can be used."""
    return (isinstance(value, int) and not isinstance(value, bool)
            and 0 <= value < COUNTER_WRAP and value not in COUNTER_INVALID)


def hour_key(moment):
    """'YYYY-MM-DDTHH' for a datetime."""
    return moment.strftime(HOUR_FORMAT)


def _round(value):
    return round(value, 3)


class EnergyMeter:
    """Lifetime kWh meter plus an hourly log of the last LOG_HOURS hours."""

    def __init__(self):
        self.energy_kwh = None
        self.source = None
        self.counter = None          # last raw local counter
        self.hours = {}              # hour key -> kWh counted in that hour
        self.cloud_seen = {}         # hour key -> cloud bucket already counted
        self.cloud_start = None      # first hour key the cloud path counted
        self.last_update = None

    # -- feeding ---------------------------------------------------------

    def _add(self, kwh, key):
        if kwh <= 0:
            return
        self.energy_kwh = _round((self.energy_kwh or 0) + kwh)
        self.hours[key] = _round(self.hours.get(key, 0) + kwh)

    def _switch(self, source):
        if self.source == source:
            return
        if self.source is not None:
            _LOGGER.info("Energy source changed from %s to %s.",
                         self.source, source)
        self.source = source
        # Start the new source from a fresh baseline so nothing is counted
        # twice.
        if source == SOURCE_LOCAL:
            self.cloud_seen = {}
            self.cloud_start = None
        else:
            self.counter = None

    def update_counter(self, value, now=None):
        """Feed one raw lifetime counter reading. Returns True if used."""
        if not counter_valid(value):
            return False
        now = now or datetime.datetime.now()
        self._switch(SOURCE_LOCAL)
        if self.energy_kwh is None:
            self.energy_kwh = 0
        if self.counter is not None:
            step = value - self.counter
            if step < 0 and self.counter - value > COUNTER_WRAP // 2:
                step += COUNTER_WRAP  # 16-bit counter rolled over
            if 0 < step <= COUNTER_MAX_STEP:
                self._add(step * COUNTER_KWH, hour_key(now))
            elif step != 0:
                _LOGGER.warning(
                    "Energy counter jumped from %s to %s; starting again "
                    "from the new value.", self.counter, value)
        self.counter = value
        self.last_update = now
        self._prune(now)
        return True

    def update_cloud(self, day_buckets, now=None):
        """Feed cloud hourly buckets: {date: [kWh for hour 0..23]}.

        Hours before the first one seen are only taken as a baseline. Hours
        in the future are ignored. Returns True if anything was used.
        """
        now = now or datetime.datetime.now()
        current = hour_key(now)
        oldest = hour_key(now - datetime.timedelta(hours=LOG_HOURS))
        self._switch(SOURCE_CLOUD)
        if self.energy_kwh is None:
            self.energy_kwh = 0
        used = False
        for day in sorted(day_buckets):
            buckets = day_buckets[day]
            if not buckets:
                continue
            for hour, value in enumerate(buckets):
                key = '{}T{:02d}'.format(day.isoformat(), hour)
                if key > current or key < oldest:
                    continue
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    continue
                used = True
                if self.cloud_start is None:
                    self.cloud_start = current
                if key < self.cloud_start:
                    continue
                seen = self.cloud_seen.get(key)
                if seen is None and key == self.cloud_start:
                    # Part of this hour may already be in a restored meter.
                    self.cloud_seen[key] = value
                    continue
                seen = seen or 0
                if value > seen:
                    self._add(value - seen, key)
                    self.cloud_seen[key] = value
        if used:
            self.last_update = now
        self._prune(now)
        return used

    def cloud_days_needed(self, now=None):
        """Dates whose cloud buckets the next fetch should ask for."""
        now = now or datetime.datetime.now()
        first = now.date()
        # Right after midnight the cloud is still settling yesterday's last
        # hour; after a restart, fetch every day since the last update.
        if now.hour == 0:
            first = first - datetime.timedelta(days=1)
        if self.last_update is not None and self.source == SOURCE_CLOUD:
            oldest = (now - datetime.timedelta(hours=LOG_HOURS)).date()
            first = min(first, max(self.last_update.date(), oldest))
        days = []
        day = first
        while day <= now.date():
            days.append(day)
            day += datetime.timedelta(days=1)
        return days

    def _prune(self, now):
        oldest = hour_key(now - datetime.timedelta(hours=LOG_HOURS))
        self.hours = {k: v for k, v in self.hours.items() if k >= oldest}
        self.cloud_seen = {
            k: v for k, v in self.cloud_seen.items() if k >= oldest}

    # -- reading ---------------------------------------------------------

    def log(self, now=None):
        """Hourly kWh for the last LOG_HOURS hours, oldest first, as
        [(hour key, kWh)]. Hours with no use are included as 0."""
        now = now or datetime.datetime.now()
        start = now.replace(minute=0, second=0, microsecond=0)
        out = []
        for back in range(LOG_HOURS - 1, -1, -1):
            key = hour_key(start - datetime.timedelta(hours=back))
            out.append((key, self.hours.get(key, 0)))
        return out

    def hour_kwh(self, now=None, back=0):
        """kWh counted in the current hour (back=0) or an earlier one."""
        now = now or datetime.datetime.now()
        moment = now - datetime.timedelta(hours=back)
        return self.hours.get(hour_key(moment), 0)

    def today_kwh(self, now=None):
        """kWh counted since local midnight (within the kept log)."""
        now = now or datetime.datetime.now()
        prefix = now.date().isoformat()
        return _round(sum(v for k, v in self.hours.items()
                          if k.startswith(prefix)))

    # -- persistence -----------------------------------------------------

    def export_state(self):
        """Plain dict to store between restarts."""
        return {
            'energy_kwh': self.energy_kwh,
            'source': self.source,
            'counter': self.counter,
            'hours': dict(self.hours),
            'cloud_seen': dict(self.cloud_seen),
            'cloud_start': self.cloud_start,
            'last_update': (self.last_update.isoformat()
                            if self.last_update else None),
        }

    def restore(self, energy_kwh=None, state=None):
        """Restore a stored meter. Never moves the meter down. Returns True
        if anything was restored."""
        restored = False
        try:
            value = float(energy_kwh) if energy_kwh is not None else None
        except (TypeError, ValueError):
            value = None
        if isinstance(state, dict):
            try:
                stored = state.get('energy_kwh')
                stored = float(stored) if stored is not None else None
            except (TypeError, ValueError):
                stored = None
            if stored is not None and (value is None or stored > value):
                value = stored
        if value is not None and value >= 0 and (
                self.energy_kwh is None or value > self.energy_kwh):
            self.energy_kwh = _round(value)
            restored = True
        if isinstance(state, dict) and self.source is None:
            source = state.get('source')
            if source in (SOURCE_LOCAL, SOURCE_CLOUD):
                self.source = source
            counter = state.get('counter')
            if source == SOURCE_LOCAL and counter_valid(counter):
                self.counter = counter
            for name in ('hours', 'cloud_seen'):
                data = state.get(name)
                if isinstance(data, dict):
                    clean = {}
                    for k, v in data.items():
                        try:
                            clean[str(k)] = float(v)
                        except (TypeError, ValueError):
                            continue
                    setattr(self, name, clean)
            start = state.get('cloud_start')
            if source == SOURCE_CLOUD and isinstance(start, str):
                self.cloud_start = start
            stamp = state.get('last_update')
            if isinstance(stamp, str):
                try:
                    self.last_update = datetime.datetime.fromisoformat(stamp)
                except ValueError:
                    pass
            restored = True
        return restored
