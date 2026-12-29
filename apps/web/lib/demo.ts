import type { Lang } from "./types";

/**
 * Cue cards for trying the demo: what to say on a call or type on WhatsApp, and what
 * should happen. Every line is one the demo script understands (no LLM key needed), except the
 * new patient's: registration needs the key. With a key, the real model handles the same lines
 * and anything else you say.
 *
 * The first names and dates of birth are the seeded demo patients (data/seed), shown so
 * anyone can pass verification. They are demo data, not real people.
 */

export type Line = string | Record<Lang, string>;

export interface Step {
  say: Line;
  then: string;
}

export interface Scenario {
  id: string;
  title: string;
  /** the seeded patient to call or chat as; "" is your own phone */
  as?: string;
  steps: Step[];
}

export function lineIn(line: Line, lang: Lang): string {
  return typeof line === "string" ? line : line[lang];
}

export function englishOf(line: Line): string | null {
  return typeof line === "string" ? null : line.en;
}

const FIRST: Line = { en: "The first one.", kn: "ಮೊದಲನೆಯದು.", hi: "पहला वाला।" };

export const CALL_SCENARIOS: Scenario[] = [
  {
    id: "new",
    title: "You are new: register and book",
    as: "",
    steps: [
      {
        say: { en: "I am a new patient.", kn: "ನಾನು ಹೊಸ ರೋಗಿ.", hi: "मैं नया मरीज़ हूँ।" },
        then: "Say your own name, date of birth and phone number. Anshin reads them back.",
      },
      {
        say: { en: "Yes, that is right.", kn: "ಹೌದು, ಸರಿಯಾಗಿದೆ.", hi: "हाँ, सही है।" },
        then: "A code goes to your phone. In this demo it shows as “Demo SMS”, here and on the front desk.",
      },
      {
        say: {
          en: "I have knee pain. Tomorrow morning, please.",
          kn: "ನನಗೆ ಮಂಡಿ ನೋವು. ನಾಳೆ ಬೆಳಿಗ್ಗೆ ಬೇಕು.",
          hi: "मुझे घुटने में दर्द है। कल सुबह चाहिए।",
        },
        then: "You do not need to know the department: the reason of the visit decides it.",
      },
    ],
  },
  {
    id: "book",
    title: "Book a check-up",
    as: "pat_ravi",
    steps: [
      {
        say: {
          en: "I'd like to book a BP check-up for tomorrow morning.",
          kn: "ನಾಳೆ ಬೆಳಿಗ್ಗೆ BP ಚೆಕಪ್ ಬುಕ್ ಮಾಡಬೇಕು.",
          hi: "कल सुबह बीपी चेकअप बुक करना है।",
        },
        then: "Anshin asks for the date of birth before she looks anything up.",
      },
      {
        say: "2 July 1988",
        then: "Ravi's date of birth. It is checked against his record, then Anshin offers two times.",
      },
      {
        say: FIRST,
        then: "Booked. The confirmation arrives in Ravi's WhatsApp and the call shows on the front desk.",
      },
    ],
  },
  {
    id: "family",
    title: "Book for his mother",
    as: "pat_ravi",
    steps: [
      {
        say: {
          en: "I need an appointment for my mother.",
          kn: "ಅಮ್ಮನಿಗೆ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು.",
          hi: "माँ के लिए अपॉइंटमेंट चाहिए।",
        },
        then: "Ravi's number is linked to his mother, Lakshmi, as her son.",
      },
      {
        say: "14 March 1962",
        then: "Lakshmi's case is already with the duty nurse, so bookings stay on hold until staff close it.",
      },
    ],
  },
  {
    id: "urgent",
    title: "Something urgent",
    steps: [
      {
        say: {
          en: "I've had chest pain since this morning.",
          kn: "ಬೆಳಿಗ್ಗೆಯಿಂದ ಎದೆ ನೋವು ಇದೆ.",
          hi: "सुबह से सीने में दर्द है।",
        },
        then: "Anshin stops at once and hands the call to the duty nurse. Open the Nurse queue to take it.",
      },
    ],
  },
  {
    id: "info",
    title: "Ask about timings",
    steps: [
      {
        say: {
          en: "When is the OPD open?",
          kn: "ಒಪಿಡಿ ಯಾವಾಗ ತೆರೆದಿರುತ್ತೆ?",
          hi: "OPD कब खुलता है?",
        },
        then: "Answered from the hospital's approved documents. If they don't cover it, a person calls back.",
      },
    ],
  },
];

/** WhatsApp: one scenario per seeded patient, in that patient's language. */
export const CHAT_SCENARIOS: Record<string, Scenario> = {
  pat_ravi: {
    id: "ravi",
    title: "Book a check-up",
    steps: [
      {
        say: {
          en: "I'd like to book a BP check-up for tomorrow morning.",
          kn: "ನಾಳೆ ಬೆಳಿಗ್ಗೆ BP ಚೆಕಪ್ ಬುಕ್ ಮಾಡಬೇಕು",
          hi: "कल सुबह बीपी चेकअप बुक करना है",
        },
        then: "Anshin asks for the date of birth first.",
      },
      {
        say: "2 July 1988",
        then: "Checked against Ravi's record. Free times come back as a list.",
      },
      { say: "1", then: "Booked, with a confirmation card. Tap Reschedule on it to move it." },
    ],
  },
  pat_farhan: {
    id: "farhan",
    title: "Move a visit",
    steps: [
      {
        say: {
          en: "I want to move my appointment.",
          kn: "ನನ್ನ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬದಲಾಯಿಸಬೇಕು",
          hi: "मुझे अपना अपॉइंटमेंट बदलना है",
        },
        then: "Farhan already has a visit with Dr. Meera Iyer.",
      },
      { say: "23 November 1981", then: "Anshin offers new times with the same doctor." },
      { say: "2", then: "Moved. The old slot is freed only after the new one is booked." },
    ],
  },
  pat_asha: {
    id: "asha",
    title: "Book after a failed attempt",
    steps: [
      {
        say: "Book General Medicine for tomorrow, please.",
        then: "Asha's last booking failed while the booking system was down.",
      },
      { say: "9 January 1997", then: "Free times come back as a list." },
      {
        say: "1",
        then: "Booked. Turn on “booking fails” in Dev first to see the callback instead.",
      },
    ],
  },
  pat_mohan: {
    id: "mohan",
    title: "Knee pain, see a doctor",
    steps: [
      {
        say: {
          en: "I need to see a doctor for my knee.",
          kn: "ಮಂಡಿಗೆ ಡಾಕ್ಟರ್ ತೋರಿಸಬೇಕು",
          hi: "घुटने के लिए डॉक्टर को दिखाना है",
        },
        then: "Anshin picks Orthopaedics from what was said.",
      },
      { say: "19 August 1954", then: "Free times with Dr. Kavitha Shetty." },
      { say: "1", then: "Booked, and confirmed in Kannada." },
    ],
  },
  pat_lakshmi: {
    id: "lakshmi",
    title: "Her case is with the nurse",
    steps: [
      {
        say: {
          en: "When will my token come up?",
          kn: "ನನ್ನ ಟೋಕನ್ ಯಾವಾಗ ಬರುತ್ತೆ?",
          hi: "मेरा टोकन कब आएगा?",
        },
        then: "Lakshmi called earlier with chest pain.",
      },
      {
        say: "14 March 1962",
        then: "The duty nurse has her case, so Anshin says so and keeps bookings on hold.",
      },
    ],
  },
  pat_priya: {
    id: "priya",
    title: "See a cardiologist",
    steps: [
      {
        say: "I'd like to see a cardiologist on Friday morning.",
        then: "Anshin picks Cardiology and Friday from what was said.",
      },
      { say: "27 May 1991", then: "Free times with Dr. Suresh Patil." },
      { say: "2", then: "Booked." },
    ],
  },
};

/** Works in any thread. */
export const CHAT_ANY: Step[] = [
  {
    say: { en: "When is the OPD open?", kn: "ಒಪಿಡಿ ಯಾವಾಗ ತೆರೆದಿರುತ್ತೆ?", hi: "OPD कब खुलता है?" },
    then: "Answered from the approved documents.",
  },
  {
    say: { en: "I have chest pain.", kn: "ಎದೆ ನೋವು ಇದೆ.", hi: "सीने में दर्द है।" },
    then: "Goes straight to the duty nurse and pauses bookings for that patient.",
  },
];

/**
 * English for the cue lines above (and the WhatsApp "change time" button), so the English
 * view can show what the person trying the demo typed in Kannada or Hindi.
 */
export function cueEnglish(): Map<string, string> {
  const out = new Map<string, string>();
  const steps = [
    ...CALL_SCENARIOS.flatMap((s) => s.steps),
    ...Object.values(CHAT_SCENARIOS).flatMap((s) => s.steps),
    ...CHAT_ANY,
  ];
  for (const { say } of steps) {
    if (typeof say === "string") continue;
    out.set(say.kn.trim(), say.en);
    out.set(say.hi.trim(), say.en);
  }
  return out;
}
