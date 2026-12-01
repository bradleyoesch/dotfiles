// Read or set the Night Shift schedule through CBBlueLightClient, the private
// CoreBrightness API that System Settings uses. macOS keeps Night Shift in a
// root-owned file, so `defaults` can't reach it.
//
//   swift night-shift.swift              print "<mode> <from> <to>", e.g. "2 04:00 03:59"
//   swift night-shift.swift 4:00 3:59    set a custom schedule (mode 2) and turn it on
//
// Struct layouts and calls match smudge/nightlight's src/macos.

import Foundation

struct Time { var hour: Int32 = 0; var minute: Int32 = 0 }
struct Schedule { var from = Time(); var to = Time() }
struct Status {
    var active: ObjCBool = false
    var enabled: ObjCBool = false
    var sunSchedulePermitted: ObjCBool = false
    var mode: Int32 = 0  // 0 off, 1 sunset to sunrise, 2 custom
    var schedule = Schedule()
    var disableFlags: UInt64 = 0
    var available: ObjCBool = false
}

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data("night-shift: \(message)\n".utf8))
    exit(1)
}

guard dlopen("/System/Library/PrivateFrameworks/CoreBrightness.framework/CoreBrightness", RTLD_NOW) != nil,
      let clientClass = NSClassFromString("CBBlueLightClient") as? NSObject.Type
else { fail("can't load CBBlueLightClient") }
let client = clientClass.init()

// Each method takes one argument and returns BOOL
typealias PointerMethod = @convention(c) (AnyObject, Selector, UnsafeMutableRawPointer) -> Bool
typealias IntMethod = @convention(c) (AnyObject, Selector, Int32) -> Bool
typealias BoolMethod = @convention(c) (AnyObject, Selector, Bool) -> Bool

func implementation<T>(_ name: String, as type: T.Type) -> (T, Selector) {
    let selector = NSSelectorFromString(name)
    guard client.responds(to: selector) else { fail("CBBlueLightClient has no \(name)") }
    return (unsafeBitCast(client.method(for: selector), to: type), selector)
}
func send(_ name: String, _ pointer: UnsafeMutableRawPointer) -> Bool {
    let (method, selector) = implementation(name, as: PointerMethod.self)
    return method(client, selector, pointer)
}
func send(_ name: String, _ value: Int32) -> Bool {
    let (method, selector) = implementation(name, as: IntMethod.self)
    return method(client, selector, value)
}
func send(_ name: String, _ value: Bool) -> Bool {
    let (method, selector) = implementation(name, as: BoolMethod.self)
    return method(client, selector, value)
}

func parse(_ text: String) -> Time? {
    let parts = text.split(separator: ":").compactMap { Int32($0) }
    guard parts.count == 2, (0...23).contains(parts[0]), (0...59).contains(parts[1]) else { return nil }
    return Time(hour: parts[0], minute: parts[1])
}

let args = Array(CommandLine.arguments.dropFirst())

if args.isEmpty {
    var status = Status()
    guard send("getBlueLightStatus:", &status) else { fail("couldn't read status") }
    let s = status.schedule
    print(String(format: "%d %02d:%02d %02d:%02d", status.mode, s.from.hour, s.from.minute, s.to.hour, s.to.minute))
    exit(0)
}

guard args.count == 2, let from = parse(args[0]), let to = parse(args[1]) else {
    fail("usage: swift night-shift.swift [HH:MM HH:MM]")
}
var schedule = Schedule(from: from, to: to)
// Changing the mode resets the on/off state, so turn it on last
guard send("setMode:", Int32(2)), send("setSchedule:", &schedule), send("setEnabled:", true) else {
    fail("couldn't set the schedule")
}
