// Self-checking testbench for uart_top.
// Run: iverilog -g2012 -o sim tb/tb_uart.v rtl/*.v && vvp sim
`timescale 1ns/1ps
`default_nettype none
module tb_uart;
    localparam real TCLK = 20.0;          // 50 MHz

    reg         clk = 0, rst_n = 0;
    reg  [2:0]  addr = 0;
    reg         we = 0, re = 0;
    reg  [15:0] wdata = 0;
    wire [15:0] rdata;
    reg         rxd = 1;
    wire        txd, irq;

    integer errors = 0, checks = 0;

    always #(TCLK/2) clk = ~clk;

    uart_top dut (.clk(clk), .rst_n(rst_n), .addr(addr), .we(we), .re(re),
                  .wdata(wdata), .rdata(rdata), .rxd(rxd), .txd(txd), .irq(irq));

    // ---------------- bus tasks ----------------
    task bus_write(input [2:0] a, input [15:0] d);
        begin
            @(negedge clk); addr = a; wdata = d; we = 1;
            @(negedge clk); we = 0;
        end
    endtask

    task bus_read(input [2:0] a, input pop, output [15:0] d);
        begin
            @(negedge clk); addr = a; re = pop; #1 d = rdata;
            @(negedge clk); re = 0;
        end
    endtask

    task check(input [255:0] what, input [15:0] got, input [15:0] exp);
        begin
            checks = checks + 1;
            if (got !== exp) begin
                errors = errors + 1;
                $display("  FAIL %0s: got %h expected %h  (t=%0t)", what, got, exp, $time);
            end
        end
    endtask

    // ---------------- serial line model ----------------
    reg [15:0] cur_div = 27;
    reg        cfg_par = 0, cfg_odd = 0, cfg_stop2 = 0;
    function real tbit; input dummy; tbit = 16.0 * cur_div * TCLK; endfunction

    // drive one frame into rxd; inject errors on request.
    // tx_scale stretches the sender's bit time (1.03 = sender 3 % slow) to test tolerance.
    real tx_scale = 1.0;
    task send_frame(input [7:0] b, input bad_par, input bad_stop);
        integer i; reg p; real tb_;
        begin
            tb_ = tbit(0) * tx_scale;
            p = cfg_odd;
            rxd = 0; #(tb_);
            for (i = 0; i < 8; i = i + 1) begin rxd = b[i]; p = p ^ b[i]; #(tb_); end
            if (cfg_par) begin rxd = p ^ bad_par; #(tb_); end
            rxd = ~bad_stop; #(tb_);
            rxd = 1;         #(tb_ * (cfg_stop2 ? 1.0 : 0.25));
        end
    endtask

    // send n back-to-back frames at the current tx_scale; return the number received intact
    task tol_trial(input integer nfr, output integer good);
        integer k; reg [15:0] rr;
        begin
            good = 0;
            for (k = 0; k < nfr; k = k + 1) send_frame(8'h55 ^ (k * 37), 0, 0);
            #(tbit(0) * 2);
            for (k = 0; k < nfr; k = k + 1) begin
                bus_read(3'd0, 1, rr);
                if (rr[7:0] == ((8'h55 ^ (k * 37)) & 8'hFF)) good = good + 1;
            end
            bus_read(3'd1, 0, rr);
            if (rr[6]) good = 0;                 // any frame error counts as a failure
            bus_write(3'd2, 16'h0303);           // flush both FIFOs
            bus_write(3'd1, 16'h00E0);           // clear sticky errors
        end
    endtask

    // monitor txd, decode frames, compare against an expected queue
    reg [7:0] exp_q [0:255];
    integer   exp_wr = 0, exp_rd = 0, tx_frames = 0;
    reg       mon_enable = 1;

    always begin : txmon
        integer i; reg [7:0] b; reg p;
        @(negedge txd);
        if (mon_enable) begin
            #(tbit(0) / 2.0);
            if (txd !== 1'b0) begin errors = errors + 1; $display("  FAIL tx start bit glitch t=%0t", $time); end
            p = cfg_odd;
            for (i = 0; i < 8; i = i + 1) begin #(tbit(0)); b[i] = txd; p = p ^ txd; end
            if (cfg_par) begin #(tbit(0)); checks = checks + 1;
                if (txd !== p) begin errors = errors + 1; $display("  FAIL tx parity byte %h", b); end end
            #(tbit(0)); checks = checks + 1;
            if (txd !== 1'b1) begin errors = errors + 1; $display("  FAIL tx stop bit byte %h", b); end
            if (cfg_stop2) begin #(tbit(0)); checks = checks + 1;
                if (txd !== 1'b1) begin errors = errors + 1; $display("  FAIL tx 2nd stop bit byte %h", b); end end
            checks = checks + 1;
            if (b !== exp_q[exp_rd[7:0]]) begin
                errors = errors + 1;
                $display("  FAIL tx byte %0d: got %h expected %h", exp_rd, b, exp_q[exp_rd[7:0]]);
            end
            exp_rd = exp_rd + 1; tx_frames = tx_frames + 1;
        end
    end

    task expect_tx(input [7:0] b); begin exp_q[exp_wr[7:0]] = b; exp_wr = exp_wr + 1; end endtask

    task wait_tx_done;
        reg [15:0] s; integer guard;
        begin
            guard = 0;
            s = 16'h0;
            while (!(s[0] && !s[4]) && guard < 2000000) begin bus_read(3'd1, 0, s); guard = guard + 1; end
            #(tbit(0) * 2);
        end
    endtask

    task set_cfg(input [15:0] d, input par, input odd, input st2);
        begin
            cur_div = d; cfg_par = par; cfg_odd = odd; cfg_stop2 = st2;
            bus_write(3'd3, d);
            bus_write(3'd2, {8'd0, 1'b0, 1'b0, 1'b0, st2, odd, par, 1'b1, 1'b1});
        end
    endtask

    // ---------------- test sequence ----------------
    reg [15:0] r;
    integer i, n;
    integer t_start;
    real    meas_bit;

    initial begin
`ifndef NO_VCD
        $dumpfile("tb_uart.vcd");
        $dumpvars(0, tb_uart);
`endif
        #(TCLK * 5) rst_n = 1;
        #(TCLK * 5);

        $display("T1 reset values");
        bus_read(3'd1, 0, r); check("status after reset", r, 16'h0005);
        bus_read(3'd2, 0, r); check("ctrl after reset",   r, 16'h0003);
        bus_read(3'd3, 0, r); check("baud after reset",   r, 16'd27);

        $display("T2 TX 8N1 @ div=27 (115.7 kbaud), FIFO fill to full");
        set_cfg(16'd27, 0, 0, 0);
        bus_write(3'd2, 16'h0002);               // tx disabled while filling
        for (i = 0; i < 16; i = i + 1) begin bus_write(3'd0, 8'hA0 + i); expect_tx(8'hA0 + i); end
        bus_read(3'd1, 0, r); check("tx_full flag", r[1], 1'b1);
        bus_read(3'd4, 0, r); check("tx_count=16", r[4:0], 5'd16);
        bus_write(3'd0, 8'hEE);                  // dropped: FIFO full
        bus_read(3'd4, 0, r); check("tx_count still 16", r[4:0], 5'd16);
        bus_write(3'd2, 16'h0003);
        // measure the bit period of the first frame
        @(negedge txd); t_start = $time; @(posedge txd);
        wait_tx_done;
        check("T2 frames", tx_frames, 16);

        $display("T3 RX 8N1 @ div=27, 16 bytes, rx_full, overrun");
        for (i = 0; i < 16; i = i + 1) send_frame(8'h30 + 3*i, 0, 0);
        repeat (40) @(negedge clk);
        bus_read(3'd1, 0, r); check("rx_full", r[3], 1'b1); check("no overrun yet", r[5], 1'b0);
        send_frame(8'h77, 0, 0);                 // 17th byte -> overrun
        repeat (40) @(negedge clk);
        bus_read(3'd1, 0, r); check("overrun set", r[5], 1'b1);
        for (i = 0; i < 16; i = i + 1) begin bus_read(3'd0, 1, r); check("rx byte", r[7:0], 8'h30 + 3*i); end
        bus_read(3'd1, 0, r); check("rx_empty after drain", r[2], 1'b1);
        bus_write(3'd1, 16'h0020);
        bus_read(3'd1, 0, r); check("overrun cleared (W1C)", r[5], 1'b0);

        $display("T4 8E2 @ div=4 (781 kbaud) TX+RX");
        set_cfg(16'd4, 1, 0, 1);
        for (i = 0; i < 8; i = i + 1) begin bus_write(3'd0, 8'h5A ^ (i*17)); expect_tx(8'h5A ^ (i*17)); end
        wait_tx_done;
        check("T4 frames", tx_frames, 24);
        for (i = 0; i < 8; i = i + 1) send_frame(8'hC3 ^ i, 0, 0);
        repeat (20) @(negedge clk);
        for (i = 0; i < 8; i = i + 1) begin bus_read(3'd0, 1, r); check("rx 8E2", r[7:0], 8'hC3 ^ i); end
        bus_read(3'd1, 0, r); check("no errors 8E2", r[7:5], 3'b000);

        $display("T5 8O1 @ div=1 (3.125 Mbaud, max rate) TX+RX");
        set_cfg(16'd1, 1, 1, 0);
        for (i = 0; i < 6; i = i + 1) begin bus_write(3'd0, 8'h01 << i); expect_tx(8'h01 << i); end
        wait_tx_done;
        check("T5 frames", tx_frames, 30);
        for (i = 0; i < 6; i = i + 1) send_frame(8'hFF - i, 0, 0);
        repeat (20) @(negedge clk);
        for (i = 0; i < 6; i = i + 1) begin bus_read(3'd0, 1, r); check("rx 8O1", r[7:0], 8'hFF - i); end

        $display("T6 parity and frame error detection");
        set_cfg(16'd8, 1, 0, 0);
        send_frame(8'h12, 1, 0);
        repeat (20) @(negedge clk);
        bus_read(3'd1, 0, r); check("parity_err", r[7:5], 3'b100);
        bus_write(3'd1, 16'h00E0);
        send_frame(8'h34, 0, 1);
        repeat (20) @(negedge clk);
        bus_read(3'd1, 0, r); check("frame_err", r[7:5], 3'b010);
        bus_write(3'd1, 16'h00E0);
        bus_read(3'd1, 0, r); check("errors cleared", r[7:5], 3'b000);
        bus_write(3'd2, 16'h0203);               // rx flush (and re-enable 8N1)
        cfg_par = 0;
        bus_read(3'd1, 0, r); check("rx flushed", r[2], 1'b1);

        $display("T7 start-bit glitch rejection");
        rxd = 0; #(TCLK * 8 * 4); rxd = 1;       // 4 ticks low (div 8) << half bit
        #(tbit(0) * 2);
        bus_read(3'd1, 0, r); check("glitch ignored", r[2], 1'b1);

        $display("T8 internal loopback @ div=13, irq");
        set_cfg(16'd13, 0, 0, 0);
        bus_write(3'd2, 16'h0063);               // loopback + irq_rx_en
        mon_enable = 0;
        check("irq low when rx empty", irq, 1'b0);
        for (i = 0; i < 10; i = i + 1) bus_write(3'd0, 8'h80 | i);
        #(tbit(0) * 10 * 11);
        check("irq high on rx data", irq, 1'b1);
        check("txd idle in loopback", txd, 1'b1);
        for (i = 0; i < 10; i = i + 1) begin bus_read(3'd0, 1, r); check("loopback byte", r[7:0], 8'h80 | i); end
        check("irq low after drain", irq, 1'b0);

        $display("T9 runtime baud change 115.2k -> 9600 (div=326)");
        set_cfg(16'd326, 0, 0, 0);
        mon_enable = 1;
        bus_write(3'd0, 8'h97); expect_tx(8'h97);
        @(negedge txd); t_start = $time; @(posedge txd);
        meas_bit = $time - t_start;
        wait_tx_done;
        check("T9 frames", tx_frames, 31);
        $display("  measured bit (start bit of 0x97) = %0.1f ns, expected %0.1f ns", meas_bit, tbit(0));
        checks = checks + 1;
        if (meas_bit < tbit(0) * 0.93 || meas_bit > tbit(0) * 1.01) begin
            errors = errors + 1; $display("  FAIL bit time");
        end

        $display("T10 receiver baud tolerance @ div=27, 8N1, 8 back-to-back frames");
        set_cfg(16'd27, 0, 0, 0);
        mon_enable = 0;
        tx_scale = 1.03; tol_trial(8, n); check("+3 % sender rate error", n, 8);
        tx_scale = 0.97; tol_trial(8, n); check("-3 % sender rate error", n, 8);
        for (i = -7; i <= 7; i = i + 1) begin           // informational sweep, not counted
            tx_scale = 1.0 + i * 0.01;
            tol_trial(8, n);
            $display("  TOL sender %0d %%: %0d/8 frames OK", i, n);
        end
        tx_scale = 1.0;

        $display("--------------------------------------------");
        $display("RESULT: %0d checks, %0d errors, %0d TX frames decoded", checks, errors, tx_frames);
        if (errors == 0) $display("TEST PASSED"); else $display("TEST FAILED");
        $finish;
    end

    initial begin #(200_000_000); $display("TIMEOUT"); $finish; end
endmodule
`default_nettype wire
