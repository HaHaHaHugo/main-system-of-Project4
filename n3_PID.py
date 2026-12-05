import time
from pubsub import pub
from event_bus import TOPIC_RPM_DATA, TOPIC_PID_OUTPUT, TOPIC_CMD_SEND


class TrapezoidalTrajectoryGenerator:
    """
    Trapezoidal Velocity Profile (ความเร่งคงที่แบบเชิงเส้น / สี่เหลี่ยมคางหมู)
    accel_rate: อัตราการเร่งความเร็ว (RPM / วินาที)
    decel_rate: อัตราการชะลอความเร็ว (RPM / วินาที)
    """
    def __init__(self, accel_rate=30.0, decel_rate=40.0):
        self.accel_rate = float(accel_rate)
        self.decel_rate = float(decel_rate)
        self.target_rpm = [0.0, 0.0, 0.0, 0.0]
        self.current_rpm = [0.0, 0.0, 0.0, 0.0]
        self.last_update = time.time()

    def set_target(self, new_target):
        self.target_rpm = [float(v) for v in new_target]
        self.last_update = time.time()

    def update(self):
        now = time.time()
        dt = now - self.last_update
        self.last_update = now

        if dt <= 0.0 or dt > 0.5:
            dt = 0.05

        for i in range(4):
            curr = self.current_rpm[i]
            targ = self.target_rpm[i]
            diff = targ - curr

            if abs(diff) < 1e-6:
                self.current_rpm[i] = targ
                continue

            # ใช้ decel_rate เมื่อชะลอเข้าใกล้ศูนย์ สวนทางกับทิศทางเดิม หรือลดความเร็วลงจากค่าปัจจุบัน
            is_decel = (
                curr != 0.0
                and (targ == 0.0 or (curr * targ < 0) or abs(targ) < abs(curr))
            )
            rate = self.decel_rate if is_decel else self.accel_rate
            max_step = rate * dt

            if abs(diff) <= max_step:
                self.current_rpm[i] = targ
            else:
                self.current_rpm[i] += max_step if diff > 0 else -max_step

        return self.current_rpm


class PIDNode:
    def __init__(
        self,
        kp=3.0,
        ki=0.3,
        kd=0.03,
        base_rpm=45.0,
        accel_rate=100.0,
        decel_rate=100.0,
    ):
        self.kp = kp
        self.ki = ki
        self.kd = kd

        # ปรับ base_rpm เป็น 45.0 ให้สอดคล้องกับความเร็วปฏิบัติการจริง (~40-50 RPM)
        self.base_rpm = base_rpm

        self.trajectory = TrapezoidalTrajectoryGenerator(
            accel_rate=accel_rate,
            decel_rate=decel_rate,
        )
        self.pwm_dirs = [-1, 1, -1, 1]

        self.prev_errors = [0.0, 0.0, 0.0, 0.0]
        self.prev_actuals = [0.0, 0.0, 0.0, 0.0]
        self.integrals = [0.0, 0.0, 0.0, 0.0]
        self.last_time = time.time()

        self.min_out = -255
        self.max_out = 255

        pub.subscribe(self.on_rpm_received, TOPIC_RPM_DATA)
        pub.subscribe(self.on_cmd_received, TOPIC_CMD_SEND)
        print("[PID Node] Anti-Spike Trapezoidal PID Activated...")

    def on_cmd_received(self, cmd):
        target = [0.0, 0.0, 0.0, 0.0]

        # เครื่องหมาย Target RPM สำหรับ 4WD Differential
        if cmd == 'W':
            target = [self.base_rpm, self.base_rpm, self.base_rpm, self.base_rpm]
        elif cmd == 'S':
            target = [-self.base_rpm, -self.base_rpm, -self.base_rpm, -self.base_rpm]
        elif cmd == 'A':
            target = [-self.base_rpm, self.base_rpm, -self.base_rpm, self.base_rpm]
        elif cmd == 'D':
            target = [self.base_rpm, -self.base_rpm, self.base_rpm, -self.base_rpm]
        elif cmd == 'X':
            target = [0.0, 0.0, 0.0, 0.0]

        self.trajectory.set_target(target)

    def reset_pid(self):
        self.prev_errors = [0.0, 0.0, 0.0, 0.0]
        self.integrals = [0.0, 0.0, 0.0, 0.0]
        self.last_time = time.time()

    def on_rpm_received(self, rpm_list):
        current_time = time.time()
        dt = current_time - self.last_time

        if dt <= 0.0 or dt > 0.5:
            dt = 0.05
            self.reset_pid()

        self.last_time = current_time
        smooth_targets = self.trajectory.update()
        pwm_output = []

        for i in range(4):
            target = smooth_targets[i]
            actual = float(rpm_list[i]) if i < len(rpm_list) else 0.0

            error = target - actual

            # P Term
            p_term = self.kp * error

            # I Term
            if abs(target) < 0.1 and abs(actual) < 1.0:
                self.integrals[i] = 0.0
            else:
                self.integrals[i] += error * dt
                self.integrals[i] = max(-30.0, min(30.0, self.integrals[i]))
            i_term = self.ki * self.integrals[i]

            # D Term (Derivative on Measurement)
            d_actual = (actual - self.prev_actuals[i]) / dt
            d_term = -self.kd * d_actual

            # รวม Output
            base_output = p_term + i_term + d_term
            directional_output = base_output * self.pwm_dirs[i]

            # เมื่อสั่งหยุดและหุ่นยนต์ชะลอจนความเร็วต่ำกว่า 1.5 RPM ให้สั่ง PWM = 0 เพื่อตัดไฟเบรกอย่างนุ่มนวล
            if abs(target) < 0.1 and abs(actual) < 1.5:
                output_clamped = 0
            else:
                output_clamped = int(max(self.min_out, min(self.max_out, directional_output)))

            pwm_output.append(output_clamped)
            self.prev_errors[i] = error
            self.prev_actuals[i] = actual

        pub.sendMessage(TOPIC_PID_OUTPUT, pwm=pwm_output)


if __name__ == "__main__":
    node = PIDNode()
    print("Testing Anti-Spike Trapezoidal PID Node...")