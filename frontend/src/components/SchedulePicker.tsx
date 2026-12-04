import { Plus, Trash2, Clock } from "lucide-react";

/** Schedule slot: a time of the day and the weekdays it runs. */
export interface ScheduleSlot {
  /** Local time in "HH:MM" (24h). */
  time: string;
  /** Weekdays (0=Sunday ... 6=Saturday). */
  days: number[];
}

const WEEKDAY_LABELS = ["D", "L", "M", "X", "J", "V", "S"];
const ALL_DAYS = [0, 1, 2, 3, 4, 5, 6];
/** Color of a selected day: fixed, it does not depend on the theme of the css. */
const DAY_SELECTED_COLOR = "#4f46e5";

/** Toggle a day in a list. */
function toggleDayInList(list: number[], day: number): number[] {
  return list.includes(day) ? list.filter((d) => d !== day) : [...list, day];
}

interface DayPickerProps {
  days: number[];
  onChange: (days: number[]) => void;
  size?: "md" | "sm";
}

/** Weekday selector rendered as a row of round toggle buttons. */
function DayPicker({ days, onChange, size = "md" }: DayPickerProps) {
  const sizeClass = size === "sm" ? "w-6 h-6 text-[10px]" : "w-7 h-7 text-xs";
  return (
    <div className="flex items-center gap-1">
      {WEEKDAY_LABELS.map((label, day) => (
        <button
          key={day}
          type="button"
          onClick={() => onChange(toggleDayInList(days, day))}
          title="Día de la semana"
          style={
            days.includes(day)
              ? { backgroundColor: DAY_SELECTED_COLOR, borderColor: DAY_SELECTED_COLOR, color: "#ffffff" }
              : { backgroundColor: "#ffffff", borderColor: "#d1d5db", color: "#6b7280" }
          }
          className={`${sizeClass} rounded-full font-medium border transition-colors`}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

interface SchedulePickerProps {
  idPrefix: string;
  enabled: boolean;
  onEnabledChange: (enabled: boolean) => void;
  time: string;
  onTimeChange: (time: string) => void;
  days: number[];
  onDaysChange: (days: number[]) => void;
  slots: ScheduleSlot[];
  onSlotsChange: (slots: ScheduleSlot[]) => void;
}

/**
 * Optional scheduler for the workflow creator setup: when it is off the
 * workflow runs manually; when it is on the user picks days, a time and
 * extra slots (repetitions).
 *
 * @param props - State and setters of the schedule.
 * @returns The scheduler section.
 */
export function SchedulePicker({
  idPrefix,
  enabled,
  onEnabledChange,
  time,
  onTimeChange,
  days,
  onDaysChange,
  slots,
  onSlotsChange,
}: SchedulePickerProps) {
  const addSlot = (): void => {
    onSlotsChange([...slots, { time: "09:00", days: [...ALL_DAYS] }]);
  };
  const updateSlot = (index: number, patch: Partial<ScheduleSlot>): void => {
    onSlotsChange(slots.map((s, i) => (i === index ? { ...s, ...patch } : s)));
  };
  const removeSlot = (index: number): void => {
    onSlotsChange(slots.filter((_, i) => i !== index));
  };

  return (
    <div className="border border-app-border rounded-lg p-3 space-y-3">
      <label className="flex items-center gap-2 text-sm font-medium text-app-text cursor-pointer">
        <input
          id={`${idPrefix}-schedule-enabled`}
          type="checkbox"
          checked={enabled}
          onChange={(e) => onEnabledChange(e.target.checked)}
          className="w-4 h-4 accent-app-primary"
        />
        <Clock size={14} className="text-app-primary" />
        Programar ejecución <span className="text-xs text-app-text-secondary">(opcional)</span>
      </label>
      <p className="text-xs text-app-text-secondary">
        Sin programación el workflow se ejecuta manualmente.
      </p>

      {enabled && (
        <div className="space-y-3 pl-1">
          <div className="flex items-center gap-3 flex-wrap">
            <label className="flex items-center gap-2 text-sm text-app-text-secondary">
              Hora
              <input
                type="time"
                value={time}
                onChange={(e) => onTimeChange(e.target.value)}
                className="border border-gray-300 rounded-lg px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
              />
            </label>
            <DayPicker days={days} onChange={onDaysChange} />
          </div>

          {slots.length > 0 && (
            <div className="space-y-2">
              {slots.map((slot, idx) => (
                <div key={idx} className="flex items-center gap-2 flex-wrap">
                  <label className="flex items-center gap-1.5 text-xs text-app-text-secondary">
                    <Clock size={12} className="text-app-primary" />
                    <input
                      type="time"
                      value={slot.time}
                      onChange={(e) => updateSlot(idx, { time: e.target.value })}
                      className="border border-gray-300 rounded-lg px-2 py-1 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-400"
                    />
                  </label>
                  <DayPicker
                    days={slot.days}
                    onChange={(d) => updateSlot(idx, { days: d })}
                    size="sm"
                  />
                  <button
                    type="button"
                    onClick={() => removeSlot(idx)}
                    className="text-red-500 hover:text-red-700"
                    title="Eliminar horario"
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
              ))}
            </div>
          )}

          <button
            type="button"
            onClick={addSlot}
            className="flex items-center gap-1.5 text-xs font-medium text-app-primary hover:text-app-primary/80 transition-colors"
          >
            <Plus size={12} />
            Agregar horario
          </button>
        </div>
      )}
    </div>
  );
}

export default SchedulePicker;
